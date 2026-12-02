"""Архив фотофиксации вне веб-приложения (Telegram-бот, Задача 5 этапа 3).

Веб-интерфейс фото не показывает (решение заказчика): записи живут в
`photos_archive` + файловом хранилище/MinIO; доступ на запись — только через
бота с проверкой прав («только свои факты»).
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import (Photo, TelegramLink, TelegramLinkCode, User,
                      WorkFact)
from ..storage import get_storage


def issue_link_code(db: Session, user: User, ttl_minutes: int = 10) -> str:
    """Одноразовый код привязки (печатается администратору в CLI)."""
    code = secrets.token_urlsafe(9)
    db.add(TelegramLinkCode(
        code_hash=hashlib.sha256(code.encode()).hexdigest(),
        user_id=user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes),
    ))
    db.commit()
    return code


def link_telegram(db: Session, code: str, telegram_id: int) -> User:
    row = db.scalar(select(TelegramLinkCode).where(
        TelegramLinkCode.code_hash == hashlib.sha256(code.encode()).hexdigest()))
    if row is None or row.used_at is not None:
        raise PermissionError("код не найден или уже использован")
    if row.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        raise PermissionError("код просрочен")
    if db.scalar(select(TelegramLink).where(TelegramLink.telegram_id == telegram_id)):
        raise PermissionError("этот telegram уже привязан")
    row.used_at = datetime.now(timezone.utc)
    db.add(TelegramLink(telegram_id=telegram_id, user_id=row.user_id))
    db.commit()
    return db.get(User, row.user_id)


def user_by_telegram(db: Session, telegram_id: int) -> User | None:
    link = db.scalar(select(TelegramLink).where(TelegramLink.telegram_id == telegram_id))
    return db.get(User, link.user_id) if link else None


def can_attach(db: Session, user: User, fact: WorkFact) -> bool:
    """Только свои факты: автор (прораб) отчёта факта или администратор."""
    if user.effective_role == "admin":
        return True
    if fact.foreman_id == user.id:
        return True
    from ..models import ShiftReport

    rep = db.get(ShiftReport, fact.report_id) if fact.report_id else None
    return bool(rep is not None and rep.foreman_id == user.id)


def attach_photo(db: Session, user: User, fact: WorkFact, blob: bytes,
                 filename: str, caption: str | None = None,
                 mime: str | None = "image/jpeg") -> Photo:
    if not can_attach(db, user, fact):
        raise PermissionError("чужой факт: привязка фото запрещена")
    ext = filename[filename.rfind("."):] if "." in filename else ".jpg"
    key = get_storage().put(blob, ext=ext)
    row = Photo(
        fact_id=fact.id, report_id=fact.report_id, filename=filename,
        storage_key=key, size_bytes=len(blob), mime=mime, caption=caption,
        is_hidden_work=bool(fact.is_hidden), archived=True, created_by_id=user.id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row
