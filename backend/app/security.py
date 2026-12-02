"""Безопасность: хеширование паролей, JWT, роли, RBAC-зависимости.

Ролевая модель (закреплена заказчиком) — 4 роли:
  foreman  — прораб (производители работ и мастера, в т.ч. мастер цеха);
  engineer — инженер (ПТО + ОПП + отдел реализации, одна роль);
  manager  — руководитель проекта;
  admin    — администратор системы (супервайзер, полный аудит).

Матрица прав (docs/ARCHITECTURE.md §4):
  * прораб вносит только СВОИ факты и отчёты; справочники, планы, зоны,
    пользователи, импорт и центр отчётов для него закрыты (403);
  * инженер и руководитель НЕ редактируют чужие факты и отчёты прорабов (403) —
    офис может только просмотреть и вернуть отчёт на доработку;
  * после отправки отчёта факты за эту дату заморожены (409) до возврата;
  * админ — супервайзер с полным аудитом.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Iterable

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext
from sqlalchemy import func, update
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db

FOREMAN = "foreman"
ENGINEER = "engineer"
MANAGER = "manager"
ADMIN = "admin"

ROLES = (FOREMAN, ENGINEER, MANAGER, ADMIN)
ROLE_TITLES = {
    FOREMAN: "Прораб",
    ENGINEER: "Инженер",
    MANAGER: "Руководитель проекта",
    ADMIN: "Администратор системы",
}
# «Офис» — все, кто проверяет/возвращает отчёты прорабов
OFFICE_ROLES = (ENGINEER, MANAGER, ADMIN)
# роли с доступом к справочникам и настройкам
STAFF_ROLES = (ENGINEER, ADMIN)
# кто может редактировать справочники и структуру объекта
EDIT_REF_ROLES = (ENGINEER, ADMIN)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer = HTTPBearer(auto_error=False)


# --------------------------------------------------------------------------- #
# пароли
# --------------------------------------------------------------------------- #
def hash_password(raw: str) -> str:
    return pwd_context.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(raw, hashed)
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# JWT
# --------------------------------------------------------------------------- #
def create_token(user_id: int, username: str, role: str, token_version: int,
                 ttl_minutes: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes or settings.access_token_ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def revoke_user_tokens(db: Session, user_id: int) -> None:
    """Invalidate all issued tokens atomically, including across worker processes."""
    from .models import User

    db.execute(update(User).where(User.id == user_id)
               .values(token_version=func.coalesce(User.token_version, 0) + 1))


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Срок действия сессии истёк")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Недействительный токен")


# --------------------------------------------------------------------------- #
# зависимости
# --------------------------------------------------------------------------- #
# Opt in only methods audited for custom roles. Unmigrated APIs continue to
# use the four existing roles, including endpoints that check ownership only.
def custom_role_access(endpoint):
    endpoint.custom_role_access = True
    return endpoint


def current_user(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
):
    from .models import AccessRole, User  # локальный импорт против циклов

    token = creds.credentials if creds else None
    if not token:  # поддержка ?token= для скачивания файлов (Excel/PDF)
        token = request.query_params.get("token")
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Требуется авторизация",
                            headers={"WWW-Authenticate": "Bearer"})
    data = decode_token(token)
    try:
        user_id = int(data["sub"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Недействительный токен")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Пользователь не найден или отключён")
    if type(data.get("ver")) is not int or data["ver"] != (user.token_version or 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Сессия завершена")
    path = request.url.path
    if path.startswith("/api/v1/"):
        path = "/api/" + path[len("/api/v1/"):]
    allowed = {("GET", "/api/auth/me"), ("POST", "/api/auth/change-password"),
               ("POST", "/api/auth/logout")}
    if user.must_change_password and (request.method, path) not in allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Необходимо сменить пароль")
    from .page_access import role_base, role_work_mode
    from .page_mode_upgrade import normalize_page_modes
    from .page_reads import has_base_role_operation, has_foreman_operation, has_page_read, request_page_path

    role = db.get(AccessRole, user.role)
    user.base_role = role_base(user.role, role)
    user.work_mode = role_work_mode(user.role, role)
    rules = normalize_page_modes(role.page_modes) if role and not role.is_deleted else {}
    user.page_modes = rules
    route_path = request_page_path(request)
    user.page_read_granted = has_page_read(rules, request, route_path)
    foreman_operation = is_foreman(user) and has_foreman_operation(rules, request, route_path)
    base_operation = has_base_role_operation(user.base_role, rules, request, route_path)
    if (user.role not in ROLES and not user.page_read_granted and not foreman_operation and not base_operation
            and not getattr(request.scope.get("endpoint"), "custom_role_access", False)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Раздел недоступен для этой роли")
    request.state.user = user
    return user


def require_roles(*roles: str, allow_page_read: bool = False):
    """Фабрика зависимостей: доступ только перечисленным ролям."""

    def _dep(user=Depends(current_user)):
        if effective_role(user) not in roles and not (allow_page_read and has_granted_page_read(user)):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Недостаточно прав (требуется роль: {', '.join(roles)})")
        return user

    return _dep


def effective_role(user):
    return getattr(user, "base_role", None) or user.role


def is_foreman(user) -> bool:
    return effective_role(user) == FOREMAN or (user.role not in ROLES and getattr(user, "work_mode", None) == "foreman")


def has_granted_page_read(user) -> bool:
    return getattr(user, "page_read_granted", False)


def ensure_page_read_roles(user, roles: Iterable[str]) -> None:
    if not has_granted_page_read(user):
        ensure_roles(user, roles)


def ensure_roles(user, roles: Iterable[str]) -> None:
    if effective_role(user) not in tuple(roles):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав для этой операции")


def ensure_owner_or_admin(user, owner_id: int, entity: str = "запись") -> None:
    """Прораб работает только со своими записями; админ — супервайзер."""
    if effective_role(user) == ADMIN:
        return
    if owner_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Нельзя изменять чужой {entity}")


def deny_office_edit(user) -> None:
    """Инженер/руководитель не редактируют чужие факты и отчёты прорабов."""
    if effective_role(user) in (ENGINEER, MANAGER):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Офис может только просмотреть и вернуть отчёт/факт на доработку",
        )


# --------------------------------------------------------------------------- #
# простая электронная подпись (без криптографии)
# --------------------------------------------------------------------------- #
def make_signature(user) -> dict:
    return {
        "name": user.full_name or user.username,
        "role": ROLE_TITLES.get(user.role, user.role),
        "signed_at": datetime.now(timezone.utc).isoformat(),
    }
