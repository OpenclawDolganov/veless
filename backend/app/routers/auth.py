"""Вход, профиль, уведомления (модуль 3.1)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..audit import write_audit
from ..config import settings
from ..database import get_db
from ..deps import full_user
from ..models import AccessRole, Notification, User, utcnow
from ..page_access import landing_for, role_base, role_work_mode
from ..schemas import LoginIn, PasswordIn, ProfileIn
from ..security import (
    is_foreman,
    ROLE_TITLES,
    custom_role_access,
    create_token,
    current_user,
    hash_password,
    revoke_user_tokens,
    verify_password,
)

router = APIRouter(tags=["auth"])
DbDep = Annotated[Session, Depends(get_db)]


def _login_payload(db: Session, user: User) -> dict:
    role = db.get(AccessRole, user.role)
    return {
        "access_token": create_token(user.id, user.username, user.role, user.token_version or 0),
        "token_type": "bearer",
        "expires_in": settings.access_token_ttl_minutes * 60,
        "user": {**full_user(user), "work_mode": role_work_mode(user.role, role), "base_role": role_base(user.role, role)},
        "role_title": role.title if role else ROLE_TITLES.get(user.role, user.role),
        "landing": landing_for(db, user.role, role),
        "settings": {
            "languages": ["ru", "sr", "kk", "uz", "tg", "ky"],
            "day_shift_deadline": settings.day_shift_deadline,
            "night_shift_deadline": settings.night_shift_deadline,
            "photos_enabled": False,   # фотофиксация исключена решением заказчика
            "max_upload_mb": settings.max_upload_mb,
        },
    }


def _login_keys(payload: LoginIn, request: Request) -> tuple[str, str]:
    uname = (payload.username or "").strip()
    ip = request.client.host if request.client else "?"
    return f"login:user:{uname.lower()}", f"login:ip:{ip}"


@router.post("/login")
def login(payload: LoginIn, request: Request, response: Response, db: DbDep):
    from .. import rate_limit

    ukey, ikey = _login_keys(payload, request)
    # защита от перебора (этап B): блокировка после серии неудачных попыток
    if settings.login_rate_limit:
        window = settings.login_lockout_minutes * 60
        for key, limit in ((ukey, settings.login_max_attempts),
                           (ikey, settings.login_ip_max_attempts)):
            over, retry = rate_limit.blocked(key, limit, window)
            if over:
                write_audit(db, action="login_rate_limited", user=None, request=request,
                            detail={"username": payload.username,
                                    "scope": key.split(":")[1]})
                raise HTTPException(
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    f"Слишком много неудачных попыток входа. "
                    f"Повторите через {max(retry // 60, 1)} мин.",
                    headers={"Retry-After": str(retry)})
    user = db.scalar(select(User).where(User.username == payload.username.strip().lower()))
    if user is None:
        user = db.scalar(select(User).where(User.username == payload.username.strip()))
    if user is None or not verify_password(payload.password, user.password_hash):
        if settings.login_rate_limit:
            rate_limit.register(ukey)
            rate_limit.register(ikey)
        write_audit(db, action="login_failed", user=user, request=request,
                    detail={"username": payload.username})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Неверный логин или пароль")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Учётная запись отключена")
    rate_limit.reset(ukey)
    if payload.language is not None:
        user.language = payload.language
    user.last_login_at = utcnow()
    db.commit()
    write_audit(db, action="login", user=user, request=request, entity="user", entity_id=user.id)
    data = _login_payload(db, user)
    response.set_cookie("veles_role", user.role, httponly=False, samesite="lax")
    return data


@router.get("/me")
@custom_role_access
def me(db: DbDep, user=Depends(current_user)):
    role = db.get(AccessRole, user.role)
    d = full_user(user)
    d["role_title"] = role.title if role else ROLE_TITLES.get(user.role, user.role)
    d["base_role"] = role_base(user.role, role)
    d["work_mode"] = role_work_mode(user.role, role)
    d["landing"] = landing_for(db, user.role, role)
    return d


@router.patch("/me")
@custom_role_access
def patch_me(payload: ProfileIn, request: Request, db: DbDep, user=Depends(current_user)):
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    if is_foreman(user):
        data["ui_mode"] = "simple"
    for k, v in data.items():
        setattr(user, k, v)
    db.commit()
    write_audit(db, action="profile_update", user=user, request=request,
                entity="user", entity_id=user.id, detail=data)
    return {**full_user(user), "work_mode": user.work_mode, "base_role": user.base_role}


@router.post("/change-password")
@custom_role_access
def change_password(payload: PasswordIn, request: Request, db: DbDep, user=Depends(current_user)):
    if not payload.current_password or not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Текущий пароль указан неверно")
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    revoke_user_tokens(db, user.id)
    db.commit()
    write_audit(db, action="password_change", user=user, request=request,
                entity="user", entity_id=user.id)
    return {"ok": True}


@router.post("/logout")
@custom_role_access
def logout(request: Request, db: DbDep, user=Depends(current_user)):
    revoke_user_tokens(db, user.id)
    db.commit()
    write_audit(db, action="logout", user=user, request=request, entity="user", entity_id=user.id)
    return {"ok": True}


# --------------------------------------------------------------------------- #
# центр уведомлений
# --------------------------------------------------------------------------- #
def _notif(n: Notification) -> dict:
    return {
        "id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
        "is_read": n.is_read, "created_at": n.created_at.isoformat() if n.created_at else None,
    }


@router.get("/notifications")
@custom_role_access
def list_notifications(db: DbDep, user=Depends(current_user), unread_only: bool = False,
                       limit: int = 100):
    q = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        q = q.where(Notification.is_read.is_(False))
    items = list(db.scalars(q.order_by(Notification.created_at.desc()).limit(min(limit, 500))).all())
    return {
        "items": [_notif(n) for n in items],
        "unread": len(db.scalars(select(Notification.id).where(
            Notification.user_id == user.id, Notification.is_read.is_(False))).all()),
    }


@router.post("/notifications/{nid}/read")
@custom_role_access
def read_notification(nid: int, db: DbDep, user=Depends(current_user)):
    n = db.get(Notification, nid)
    if not n or n.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Уведомление не найдено")
    n.is_read = True
    db.commit()
    return _notif(n)


@router.post("/notifications/read-all")
@custom_role_access
def read_all(db: DbDep, user=Depends(current_user)):
    db.execute(update(Notification)
               .where(Notification.user_id == user.id, Notification.is_read.is_(False))
               .values(is_read=True))
    db.commit()
    return {"ok": True, "unread": 0}


@router.delete("/notifications/{nid}")
@custom_role_access
def delete_notification(nid: int, db: DbDep, user=Depends(current_user)):
    n = db.get(Notification, nid)
    if not n or n.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Уведомление не найдено")
    db.delete(n)
    db.commit()
    return {"ok": True}
