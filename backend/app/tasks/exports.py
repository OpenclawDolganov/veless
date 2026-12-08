"""Тяжёлые экспорты в фоне: файл складывается в `settings.exports_dir`,
статус и скачивание — через /api/tasks/{id} и /api/tasks/{id}/download.

Синхронные эндпоинты выгрузок сохранены без изменений (обратная совместимость);
фоновый режим — дополнительный API (POST /api/tasks/export).
"""
from __future__ import annotations

import pathlib
from datetime import datetime, timezone

from ..celery_app import celery_app
from ..config import settings
from ..database import SessionLocal
from ..models import BackgroundTask

KINDS = ("report_center", "shift", "stock")


def _touch(task_id: str, **fields):
    with SessionLocal() as db:
        t = db.get(BackgroundTask, task_id)
        if t is None:
            return
        for k, v in fields.items():
            setattr(t, k, v)
        db.commit()


def _save(task_id: str, ext: str, blob: bytes) -> dict:
    d = pathlib.Path(settings.exports_dir)
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{task_id}.{ext}"
    path.write_bytes(blob)
    return {"filename": path.name, "path": str(path), "size": len(blob)}


@celery_app.task(name="veles.exports.build")
def build_export(task_id: str, kind: str, params: dict) -> dict:
    _touch(task_id, state="running", started_at=datetime.now(timezone.utc))
    try:
        if kind not in KINDS:
            raise ValueError(f"неизвестный вид экспорта: {kind}")
        with SessionLocal() as db:
            if kind == "report_center":
                from ..services import report_center as rc

                rows = rc.run_report(db, params["report_code"], params.get("filters") or {},
                                     (params.get("groupings") or None),
                                     (params.get("columns") or None))
                columns = rc.column_labels(params["report_code"], params.get("columns")) or (list(rows[0].keys()) if rows else [])
                title = rc.REPORTS[params["report_code"]]["title"]
                fmt = (params.get("format") or "xlsx").lower()
                if fmt == "csv":
                    blob, ext = rc.to_csv(rows, columns), "csv"
                elif fmt == "pdf":
                    blob, ext = rc.to_pdf(title, rows, columns), "pdf"
                else:
                    blob, ext = rc.to_xlsx(title, rows, columns), "xlsx"
                res = _save(task_id, ext, blob)
                res.update(rows=len(rows), title=title, format=fmt)
            elif kind == "shift":
                from sqlalchemy import select

                from ..models import ShiftReport
                from ..services.shift_xlsx import shift_report_bytes

                rep = db.scalar(select(ShiftReport).where(ShiftReport.id == params["report_id"]))
                if rep is None:
                    raise ValueError("отчёт не найден")
                blob = shift_report_bytes(db, rep)
                res = _save(task_id, "xlsx", blob)
                res.update(title=f"Отчёт за смену #{rep.id}")
            else:  # stock
                from ..routers import stock as stock_r

                resp = stock_r.stock_export(db, None, cut=params.get("cut") or "section")
                res = _save(task_id, "xlsx", resp.body)
                res.update(title=f"Склад: разрез {params.get('cut') or 'section'}")
        _touch(task_id, state="success", result=res,
               finished_at=datetime.now(timezone.utc))
        return res
    except Exception as e:  # noqa: BLE001 — статус задачи важнее стектрейса
        _touch(task_id, state="failure", error=f"{type(e).__name__}: {e}",
               finished_at=datetime.now(timezone.utc))
        return {"error": f"{type(e).__name__}: {e}"}
