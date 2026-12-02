"""Центр уведомлений: создание и рассылка системных уведомлений."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .page_access import user_role_filter
from .models import Notification, User


def notify(
    db: Session,
    user_ids: list[int],
    *,
    title: str,
    body: str | None = None,
    kind: str = "info",
    link: str | None = None,
) -> list[Notification]:
    created: list[Notification] = []
    for uid in {u for u in user_ids if u}:
        n = Notification(user_id=uid, title=title, body=body, kind=kind, link=link)
        db.add(n)
        created.append(n)
    db.commit()
    return created


def notify_roles(db: Session, roles: tuple[str, ...], **kwargs) -> list[Notification]:
    ids = [u.id for u in db.scalars(select(User).where(user_role_filter(roles), User.is_active.is_(True)))]
    return notify(db, ids, **kwargs)


def unread_count(db: Session, user_id: int) -> int:
    return len(
        db.scalars(
            select(Notification).where(
                Notification.user_id == user_id, Notification.is_read.is_(False)
            )
        ).all()
    )
