"""Celery-приложение «ВелесстройМонтаж»: брокер/бэкенд — Redis (REDIS_URL).

Режимы:
  * CELERY_TASK_ALWAYS_EAGER=1 — задачи выполняются синхронно в процессе API
    (тесты `scripts/run_tests.sh`, разработка без Redis);
  * иначе — задачи уходит воркеру (`docker compose`: сервис worker).

Задачи: app.tasks.mailing (рассылка центра отчётов по расписанию),
        app.tasks.exports (тяжёлые XLSX/PDF выгрузки в фоне).
"""
from __future__ import annotations

from celery import Celery

from .config import settings

celery_app = Celery(
    "veles",
    broker=settings.redis_url,
    backend=settings.redis_url,
)
celery_app.conf.update(
    task_always_eager=settings.celery_task_always_eager,
    task_eager_propagates=False,
    broker_connection_retry_on_startup=True,
    result_expires=3600,
    timezone="UTC",
    enable_utc=True,
    imports=("app.tasks.mailing", "app.tasks.exports"),
)
