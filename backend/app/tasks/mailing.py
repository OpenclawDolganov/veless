"""Рассылка отчётов центра отчётов по расписанию — теперь задача Celery.

Поведение сохранено: тот же `services.scheduler.run_schedule_once`
(форматы xlsx/csv/pdf, роли+адресаты, SMTP или уведомления, журнал доставок).
"""
from __future__ import annotations

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import ReportSchedule


@celery_app.task(name="veles.mailing.run_schedule")
def run_schedule_task(schedule_id: int, trigger: str = "scheduler") -> dict:
    with SessionLocal() as db:
        sched = db.get(ReportSchedule, schedule_id)
        if sched is None:
            return {"ok": False, "trigger": trigger, "error": "расписание не найдено"}
        from ..services.scheduler import run_schedule_once

        return run_schedule_once(db, sched, trigger=trigger)
