"""Журнал аудита: фиксация значимых действий (вход, подписи, возвраты, CRUD)."""
from __future__ import annotations

from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from .models import AuditLog


def write_audit(
    db: Session,
    *,
    action: str,
    user=None,
    entity: str | None = None,
    entity_id: Any = None,
    detail: dict | None = None,
    request: Request | None = None,
    commit: bool = True,
) -> AuditLog:
    log = AuditLog(
        user_id=getattr(user, "id", None),
        username=getattr(user, "username", None),
        action=action,
        entity=entity,
        entity_id=None if entity_id is None else str(entity_id),
        detail=detail or None,
        ip=request.client.host if request is not None and request.client else None,
        user_agent=(request.headers.get("user-agent") or "")[:255] if request is not None else None,
    )
    db.add(log)
    if commit:
        db.commit()
        db.refresh(log)
    return log
