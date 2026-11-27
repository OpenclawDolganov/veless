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
def create_token(user_id: int, username: str, role: str, ttl_minutes: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes or settings.access_token_ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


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
def current_user(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
):
    from .models import User  # локальный импорт против циклов

    token = creds.credentials if creds else None
    if not token:  # поддержка ?token= для скачивания файлов (Excel/PDF)
        token = request.query_params.get("token")
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Требуется авторизация",
                            headers={"WWW-Authenticate": "Bearer"})
    data = decode_token(token)
    user = db.get(User, int(data["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Пользователь не найден или отключён")
    request.state.user = user
    return user


def require_roles(*roles: str):
    """Фабрика зависимостей: доступ только перечисленным ролям."""

    def _dep(user=Depends(current_user)):
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Недостаточно прав (требуется роль: {', '.join(roles)})")
        return user

    return _dep


def ensure_roles(user, roles: Iterable[str]) -> None:
    if user.role not in tuple(roles):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Недостаточно прав для этой операции")


def ensure_owner_or_admin(user, owner_id: int, entity: str = "запись") -> None:
    """Прораб работает только со своими записями; админ — супервайзер."""
    if user.role == ADMIN:
        return
    if owner_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Нельзя изменять чужой {entity}")


def deny_office_edit(user) -> None:
    """Инженер/руководитель не редактируют чужие факты и отчёты прорабов."""
    if user.role in (ENGINEER, MANAGER):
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
