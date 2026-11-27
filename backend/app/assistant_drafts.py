"""Виртуальный помощник, этап 2 концепта docs/AI_ASSISTANT.md: черновики текстов.

Три детерминированных черновика (правила берут факты из данных, модель лишь
полирует формулировку при ASSISTANT_LLM=on):
  deviation     — причина отклонения объёма работы от плана (прораб);
  return_reason — причина возврата отчёта офисом (инженер/руководитель);
  reply_return  — ответ прораба на причину возврата (в примечание отчёта).
Черновик всегда редактирует человек: кнопки «править/принять» в SPA.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from .models import ShiftReport, ShiftWorkItem

BAD_WEATHER = ("дожд", "снег", "гроз", "ветер", "мороз", "метел", "ливен")
# обязательные этапы отчёта (machinery/materials — опциональны, verified/
# returned — статусы, а не этапы заполнения)
REQUIRED_STAGES = {
    "rollcall": "перекличка",
    "works": "работы за смену",
    "timesheet": "табель (часы)",
}


def draft_deviation(db: Session, r: ShiftReport, item: ShiftWorkItem | None,
                    volume: float | None = None,
                    planned: float | None = None) -> tuple[str, list[str]]:
    """Причина отклонения фактического объёма от планового по фактам дня."""
    vol = volume if volume is not None else (item.volume if item else 0) or 0
    pl = planned if planned is not None else (
        item.planned_volume if item else None) or 0
    unit = (item.work_type.unit if item and item.work_type else "") or "ед."
    hints: list[str] = []
    facts: list[str] = []
    weather = (r.weather or "").strip().lower()
    if weather and any(w in weather for w in BAD_WEATHER):
        hints.append(f"неблагоприятная погода ({r.weather.strip()})")
        facts.append("weather")
    idle = [m for m in (r.machinery_items or []) if (m.hours_idle or 0) > 0]
    if idle:
        h = sum(m.hours_idle or 0 for m in idle)
        hints.append(f"простой техники {h:.1f} м-ч")
        facts.append("machinery_idle")
    present = sum(1 for x in (r.rollcall or []) if x.present)
    total = len(r.rollcall or [])
    if total and present < total:
        hints.append(f"неполная явка бригады ({present} из {total})")
        facts.append("rollcall")
    if not hints:
        hints.append("уточнение объёмов по исполнительной документации")
        facts.append("exec_docs")
    text = (f"Объём принят {vol:.1f} {unit} из плановых {pl:.1f} {unit}: "
            + "; ".join(hints) + ".")
    return text, facts


def draft_return_reason(db: Session, r: ShiftReport) -> tuple[str, list[str]]:
    """Причина возврата: незакрытые этапы + замечания автоэкспертизы."""
    from .routers.assistant import report_remarks
    from .routers.reports import report_dict
    d = report_dict(db, r)
    stages = d.get("stages") or {}
    missing = [t for k, t in REQUIRED_STAGES.items() if not stages.get(k)]
    remarks = report_remarks(db, r)
    parts: list[str] = []
    facts: list[str] = []
    if missing:
        parts.append("не заполнены этапы: " + ", ".join(missing))
        facts.append("missing_stages")
    if remarks:
        parts.append("замечания автоэкспертизы: "
                     + "; ".join(x["title"] for x in remarks[:4]))
        facts.append("remarks")
    if not parts:
        parts.append("объёмы не сходятся с РД — приложите пояснения и схему")
        facts.append("rd_mismatch")
    text = ("Отчёт возвращён на доработку: " + "; ".join(parts)
            + ". Исправьте и отправьте повторно.")
    return text, facts


def draft_reply_return(db: Session, r: ShiftReport) -> tuple[str, list[str]]:
    """Ответ прораба на причину возврата: что устранено по текущему состоянию."""
    from .routers.assistant import report_remarks
    remarks = report_remarks(db, r)
    reason = (r.return_reason or "причина не указана").strip()
    if not remarks:
        tail = ("замечания устранены, отчёт дополнен по причине возврата "
                "и готов к повторной отправке.")
        facts = ["resolved"]
    else:
        tail = ("частично устранено; перед отправкой закройте: "
                + "; ".join(x["title"] for x in remarks[:4]) + ".")
        facts = ["open_remarks"]
    text = f"По причине возврата «{reason}»: {tail}"
    return text, facts
