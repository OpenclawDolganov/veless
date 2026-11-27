"""Баг-фикс «неявившиеся в работах»: единая проверка явки по перекличке.

Сотрудник, не отмеченный как вышедший на смену (ShiftRollcall.present),
не может числиться исполнителем работ ежедневного отчёта. Логика вынесена
из routers/reports.py в сервис, чтобы её переиспользовали и другие пути
записи (табель и т.п.) без циклических импортов.
"""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ShiftRollcall, Worker


def present_worker_ids(db: Session, report_id: int) -> set[int]:
    """worker_id сотрудников с отметкой «вышел» в перекличке отчёта."""
    return set(db.scalars(select(ShiftRollcall.worker_id).where(
        ShiftRollcall.report_id == report_id,
        ShiftRollcall.present.is_(True))).all())


def ensure_present_workers(db: Session, report_id: int, worker_ids) -> None:
    """422, если среди worker_ids есть сотрудники без явки в перекличке.

    Если сотрудник из бригады не вышел на работу (present=False) или отсутствует
    в перекличке — попытка назначить его исполнителем работы отклоняется.
    """
    ids = {int(w) for w in worker_ids if w is not None}
    if not ids:
        return
    missing = sorted(ids - present_worker_ids(db, report_id))
    if missing:
        names = ", ".join(str(w.full_name) for w in db.scalars(
            select(Worker).where(Worker.id.in_(missing))).all()) or ", ".join(map(str, missing))
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Нельзя добавить в работы сотрудников без явки в перекличке: " + names)
