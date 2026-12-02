"""Фоновые задачи: запуск тяжёлых экспортов и отслеживание статуса (Celery).

Существующие синхронные эндпоинты выгрузок не изменены; этот роутер — дополнительный
канал: POST /api/tasks/export → GET /api/tasks/{id} → GET /api/tasks/{id}/download.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import BackgroundTask, User
from ..security import current_user
from ..tasks.exports import KINDS, build_export

DbDep = Annotated[Session, Depends(get_db)]

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class ExportRequest(BaseModel):
    kind: str = Field(..., description="report_center | shift | stock")
    params: dict = Field(default_factory=dict)


def _row(t: BackgroundTask) -> dict:
    return {
        "task_id": t.id, "kind": t.kind, "state": t.state,
        "params": t.params, "result": t.result, "error": t.error,
        "user_id": t.user_id,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "started_at": t.started_at.isoformat() if t.started_at else None,
        "finished_at": t.finished_at.isoformat() if t.finished_at else None,
    }


def _get_own(db, user: User, task_id: str) -> BackgroundTask:
    t = db.get(BackgroundTask, task_id)
    if t is None:
        raise HTTPException(404, "Задача не найдена")
    if t.user_id != user.id and user.effective_role != "admin":
        raise HTTPException(403, "Чужая фоновая задача")
    return t


@router.post("/export")
def create_export(body: ExportRequest, db: DbDep, user=Depends(current_user)):
    """Поставить тяжёлую выгрузку в фон (не блокирует воркер API)."""
    if body.kind not in KINDS:
        raise HTTPException(422, f"kind должен быть одним из: {', '.join(KINDS)}")
    task = BackgroundTask(id=uuid.uuid4().hex, kind=f"export:{body.kind}",
                          state="queued", params=body.params, user_id=user.id)
    db.add(task)
    db.commit()
    build_export.delay(task.id, body.kind, body.params)
    db.refresh(task)
    return _row(task)


@router.get("")
def list_tasks(db: DbDep, user=Depends(current_user), limit: int = 50):
    q = select(BackgroundTask).order_by(BackgroundTask.created_at.desc()).limit(min(limit, 200))
    if user.effective_role != "admin":
        q = q.where(BackgroundTask.user_id == user.id)
    return {"items": [_row(t) for t in db.scalars(q).all()]}


@router.get("/{task_id}")
def task_status(task_id: str, db: DbDep, user=Depends(current_user)):
    """Статус: queued → running → success | failure (+ результат/ошибка)."""
    return _row(_get_own(db, user, task_id))


@router.get("/{task_id}/download")
def task_download(task_id: str, db: DbDep, user=Depends(current_user)):
    t = _get_own(db, user, task_id)
    if t.state != "success" or not (t.result or {}).get("path"):
        raise HTTPException(409, f"Файл ещё не готов (state={t.state})")
    import pathlib

    p = pathlib.Path(t.result["path"])
    if not p.exists():
        raise HTTPException(410, "Файл удалён ротацией")
    return FileResponse(str(p), filename=p.name)
