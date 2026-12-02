"""Пользователи, логины ИТР, сброс паролей, аудит (модуль 3.12 — раздел админа).

Правила:
  * пользователи создаются и ОТКЛЮЧАЮТСЯ (без удаления);
  * сброс пароля — администратором;
  * шифр прораба (code) используется в эталонной форме «Отчёт за смену»;
  * журнал аудита доступен только администратору (`/api/audit`).
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..audit import write_audit
from ..database import get_db
from ..deps import full_user, get_or_404
from ..models import AccessRole, AuditLog, User
from ..page_access import ensure_admin_remains, lock_access, role_base, role_work_mode, validate_role
from ..schemas import ResetPasswordIn, UserIn, UserPatch
from ..security import ADMIN, FOREMAN, ROLE_TITLES, ensure_roles, hash_password, revoke_user_tokens
from ..security import require_roles

router = APIRouter(tags=["users"])
DbDep = Annotated[Session, Depends(get_db)]
AdminDep = Annotated[User, Depends(require_roles(ADMIN))]
AdminReadDep = Annotated[User, Depends(require_roles(ADMIN, allow_page_read=True))]


def _with_titles(db: Session, u: User) -> dict:
    d = full_user(u)
    role = db.get(AccessRole, u.role)
    d["role_title"] = role.title if role else ROLE_TITLES.get(u.role, u.role)
    d["base_role"] = role_base(u.role, role)
    return d


@router.get("/users")
def list_users(db: DbDep, admin: AdminReadDep, role: str | None = None, active: bool | None = None,
               search: str | None = None):
    q = select(User)
    if role:
        q = q.where(User.role == role)
    if active is not None:
        q = q.where(User.is_active.is_(active))
    items = list(db.scalars(q.order_by(User.role, User.full_name)).all())
    if search:
        s = search.strip().lower()
        items = [u for u in items
                 if s in u.full_name.lower() or s in u.username.lower() or s in (u.code or "").lower()]
    return {"items": [_with_titles(db, u) for u in items], "count": len(items),
            "roles": [{"id": role.code, "title": role.title, "base_role": role_base(role.code, role),
                       "work_mode": role_work_mode(role.code, role)}
                      for role in db.scalars(select(AccessRole).where(AccessRole.is_deleted.is_not(True)).order_by(AccessRole.title))]}


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(payload: UserIn, request: Request, db: DbDep, admin: AdminDep):
    lock_access(db, admin)
    validate_role(db, payload.role)
    username = payload.username.strip().lower()
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Логин «{username}» уже занят")
    if payload.code and db.scalar(select(User).where(User.code == payload.code)):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Шифр «{payload.code}» уже используется")
    u = User(
        username=username,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
        position=payload.position,
        organization_id=payload.organization_id,
        worker_id=payload.worker_id,
        section_id=payload.section_id,
        language=payload.language,
        ui_mode="simple" if role_work_mode(payload.role, db.get(AccessRole, payload.role)) == "foreman" else payload.ui_mode,
        code=payload.code,
        phone=payload.phone,
        email=payload.email,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    write_audit(db, action="user_create", user=admin, request=request, entity="user",
                entity_id=u.id, detail={"username": u.username, "role": u.role})
    return _with_titles(db, u)


@router.patch("/users/{uid}")
def patch_user(uid: int, payload: UserPatch, request: Request, db: DbDep, admin: AdminDep):
    lock_access(db, admin)
    u = get_or_404(db, User, uid, "Пользователь")
    data = payload.model_dump(exclude_unset=True)
    if "role" in data:
        validate_role(db, data["role"])
    if "is_active" in data and data["is_active"] is None:
        raise HTTPException(422, "Укажите состояние учётной записи")
    ensure_admin_remains(db, u, role=data.get("role", u.role), active=data.get("is_active", u.is_active))
    new_role = data.get("role") or u.role
    if role_work_mode(new_role, db.get(AccessRole, new_role)) == "foreman":
        data["ui_mode"] = "simple"
    if data.get("code"):
        other = db.scalar(select(User).where(User.code == data["code"], User.id != uid))
        if other:
            raise HTTPException(status.HTTP_409_CONFLICT, "Шифр уже используется другим пользователем")
    changed = {}
    for k, v in data.items():
        if getattr(u, k) != v:
            changed[k] = {"old": getattr(u, k), "new": v}
            setattr(u, k, v)
    if data.get("is_active") is False or "role" in changed:
        revoke_user_tokens(db, u.id)
    write_audit(db, action="user_update", user=admin, request=request, entity="user",
                entity_id=u.id, detail=changed, commit=False)
    db.commit()
    return _with_titles(db, u)


@router.post("/users/{uid}/deactivate")
def deactivate_user(uid: int, request: Request, db: DbDep, admin: AdminDep):
    lock_access(db, admin)
    u = get_or_404(db, User, uid, "Пользователь")
    if u.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нельзя отключить собственную учётную запись")
    ensure_admin_remains(db, u, role=u.role, active=False)
    u.is_active = False
    revoke_user_tokens(db, u.id)
    db.commit()
    write_audit(db, action="user_deactivate", user=admin, request=request, entity="user", entity_id=u.id)
    return _with_titles(db, u)


@router.post("/users/{uid}/activate")
def activate_user(uid: int, request: Request, db: DbDep, admin: AdminDep):
    u = get_or_404(db, User, uid, "Пользователь")
    u.is_active = True
    db.commit()
    write_audit(db, action="user_activate", user=admin, request=request, entity="user", entity_id=u.id)
    return _with_titles(db, u)


@router.post("/users/{uid}/reset-password")
def reset_password(uid: int, payload: ResetPasswordIn, request: Request, db: DbDep, admin: AdminDep):
    u = get_or_404(db, User, uid, "Пользователь")
    u.password_hash = hash_password(payload.new_password)
    u.must_change_password = True
    revoke_user_tokens(db, u.id)
    db.commit()
    write_audit(db, action="password_reset", user=admin, request=request, entity="user", entity_id=u.id)
    return {"ok": True, "user": _with_titles(db, u)}


@router.post("/users/{uid}/auto-code")
def auto_code(uid: int, request: Request, db: DbDep, admin: AdminDep):
    """Авто-шифр прораба (для колонки «шифр прораба» в форме «Отчёт за смену»)."""
    u = get_or_404(db, User, uid, "Пользователь")
    n = (db.scalar(select(func.count(User.id)).where(User.code.is_not(None))) or 0) + 1
    prefix = {"foreman": "ПС", "engineer": "ИТР", "manager": "РП", "admin": "АДМ"}.get(role_base(u.role, db.get(AccessRole, u.role)) or u.role, "ПО")
    code = f"{prefix}-{n:03d}"
    while db.scalar(select(User).where(User.code == code, User.id != u.id)):
        n += 1
        code = f"{prefix}-{n:03d}"
    u.code = code
    db.commit()
    write_audit(db, action="user_auto_code", user=admin, request=request, entity="user",
                entity_id=u.id, detail={"code": code})
    return _with_titles(db, u)


# --------------------------------------------------------------------------- #
# журнал аудита
# --------------------------------------------------------------------------- #
@router.get("/audit")
def audit_list(db: DbDep, admin: AdminReadDep,
               action: str | None = None, user_id: int | None = None,
               entity: str | None = None, search: str | None = None,
               date_from: str | None = None, date_to: str | None = None,
               limit: int = Query(default=200, le=2000), offset: int = 0):
    q = select(AuditLog)
    if action:
        q = q.where(AuditLog.action == action)
    if user_id:
        q = q.where(AuditLog.user_id == user_id)
    if entity:
        q = q.where(AuditLog.entity == entity)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    items = list(db.scalars(q.order_by(AuditLog.ts.desc(), AuditLog.id.desc())
                            .limit(limit).offset(offset)).all())
    if search:
        s = search.lower()
        items = [a for a in items if s in (a.action or "").lower()
                 or s in (a.username or "").lower() or s in str(a.detail or "").lower()]
    if date_from:
        items = [a for a in items if a.ts.date().isoformat() >= date_from[:10]]
    if date_to:
        items = [a for a in items if a.ts.date().isoformat() <= date_to[:10]]
    return {
        "items": [{
            "id": a.id, "ts": a.ts.isoformat() if a.ts else None, "action": a.action,
            "user": a.username, "user_id": a.user_id, "entity": a.entity,
            "entity_id": a.entity_id, "detail": a.detail, "ip": a.ip,
            "user_agent": a.user_agent,
        } for a in items],
        "total": int(total), "limit": limit, "offset": offset,
        "actions": sorted({x for (x,) in db.execute(select(AuditLog.action).distinct())}),
    }
