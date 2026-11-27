"""LLM-слой виртуального помощника (этап 1-LLM концепта docs/AI_ASSISTANT.md).

«Вопросы к данным» для инженера и руководителя: контекст строится ТОЛЬКО из
агрегатов в scope токена пользователя и проходит шлюз обезличивания
(ФИО сотрудников/пользователей → «сотрудник №N» / «пользователь №N»).
Модель не считает: все числа готовит детерминированный слой, LLM лишь
формулирует ответ по предоставленным фактам.

Режимы (настройка ASSISTANT_LLM):
  off  — вопросы к данным выключены (503 llm_off);
  stub — шаблонный ответ из детерминированных фактов, без модели (демо/тесты);
  on   — локальный Ollama-совместимый API (on-prem only; внешних API нет).
"""
from __future__ import annotations

from datetime import date as _date
from datetime import timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .models import (
    RebarPosition, ShiftReport, ShiftWorkItem, User, WorkType, Worker,
)

ASK_ROLES = ("engineer", "manager")

SYS_PROMPT = (
    "Ты — виртуальный помощник системы учёта строительных работ "
    "«ВелесстройМонтаж». Отвечай по-русски, кратко (2–6 предложений), строго "
    "по предоставленным данным. Не выдумывай числа и факты: если данных не "
    "хватает — скажи об этом прямо. Ты не подписываешь, не отправляешь, не "
    "проверяешь и не возвращаешь отчёты — только подсказываешь. Персональные "
    "данные не запрашивай: контекст уже обезличен."
)


class LLMUnavailable(Exception):
    """Модель недоступна, ответила ошибкой или не уложилась в таймаут."""


# --------------------------------------------------------------------------- #
# шлюз обезличивания контекста
# --------------------------------------------------------------------------- #
def anonymize(db: Session, text: str) -> str:
    """Заменяет ФИО сотрудников и пользователей на нумерованные плейсхолдеры."""
    for model, ph in ((Worker, "сотрудник"), (User, "пользователь")):
        for i, row in enumerate(db.scalars(select(model)).all(), 1):
            name = (getattr(row, "full_name", "") or "").strip()
            if name and len(name) > 3 and name in text:
                text = text.replace(name, f"{ph} №{i}")
    return text


# --------------------------------------------------------------------------- #
# контекст вопроса: агрегаты в scope роли
# --------------------------------------------------------------------------- #
def build_context(db: Session, user: User) -> tuple[list[str], list[str], dict]:
    """Возвращает (строки контекста, ключи секций, факты для stub-ответа)."""
    today = _date.today()
    week_start = today - timedelta(days=today.weekday())
    keys: list[str] = []
    lines: list[str] = []
    facts: dict = {}

    reps = db.scalars(select(ShiftReport).where(
        ShiftReport.report_date >= week_start)).all()
    sent = sum(1 for x in reps if x.status in ("submitted", "verified"))
    ver = sum(1 for x in reps if x.status == "verified")
    ret = sum(1 for x in reps if x.status == "returned")
    keys.append("week")
    lines.append(
        f"Неделя с {week_start.isoformat()}: отчётов {len(reps)}, "
        f"отправлено {sent}, проверено {ver}, возвращено {ret}.")
    facts.update(week_total=len(reps), week_sent=sent, week_ver=ver, week_ret=ret)

    queue = db.scalars(select(ShiftReport).where(ShiftReport.status == "submitted")
                       .order_by(ShiftReport.submitted_at.asc())).all()
    keys.append("queue")
    tail = ("; старейшие: " + ", ".join(
        f"№{r.id} от {r.report_date.isoformat()}" for r in queue[:5]) if queue else "")
    lines.append(f"Очередь проверки: {len(queue)} отчёт(а/ов){tail}.")
    facts["queue_n"] = len(queue)

    top = db.execute(
        select(WorkType.name, func.sum(ShiftWorkItem.volume),
               func.sum(ShiftWorkItem.hours))
        .join(ShiftWorkItem, ShiftWorkItem.work_type_id == WorkType.id)
        .join(ShiftReport, ShiftWorkItem.report_id == ShiftReport.id)
        .where(ShiftReport.report_date >= week_start)
        .group_by(WorkType.name)
        .order_by(func.sum(ShiftWorkItem.volume).desc())
        .limit(5)).all()
    if top:
        keys.append("works_top")
        lines.append("Топ объёмов работ за неделю: " + "; ".join(
            f"{n} — {v:,.1f} (часов {h:,.0f})".replace(",", " ")
            for n, v, h in top) + ".")
        facts.update(top_work=top[0][0], top_volume=round(top[0][1] or 0, 1))

    pos = db.scalars(select(RebarPosition).where(
        RebarPosition.is_active.is_(True))).all()
    plan = sum(x.planned_weight or 0 for x in pos)
    made = sum(x.manufactured_weight or 0 for x in pos)
    if plan:
        keys.append("rebar")
        lines.append(
            f"Арматура по РД: изготовлено {made:,.0f} кг из {plan:,.0f} кг "
            f"({made / plan * 100:.0f}%).".replace(",", " "))
        facts.update(rebar_made=round(made), rebar_plan=round(plan))

    return [anonymize(db, x) for x in lines], keys, facts


# --------------------------------------------------------------------------- #
# ответы
# --------------------------------------------------------------------------- #
def stub_answer(question: str, facts: dict) -> str:
    """Шаблонный ответ детерминированного слоя (режим stub, без модели)."""
    parts = [
        f"По данным на сегодня: за неделю отчётов {facts.get('week_total', 0)} "
        f"(отправлено {facts.get('week_sent', 0)}, возвращено "
        f"{facts.get('week_ret', 0)}), в очереди проверки — "
        f"{facts.get('queue_n', 0)}."
    ]
    if facts.get("top_work"):
        parts.append(f"Наибольший объём недели — {facts['top_work']}: "
                     f"{facts.get('top_volume', 0)}.")
    if facts.get("rebar_plan"):
        parts.append(f"Арматура: {facts.get('rebar_made', 0)} кг из "
                     f"{facts['rebar_plan']} кг по РД.")
    parts.append("(stub-режим без модели: живые формулировки включаются "
                 "локальной qwen3:4b при ASSISTANT_LLM=on.)")
    return " ".join(parts)


def _chat(messages: list[dict]) -> str:
    """Один запрос к локальному Ollama-совместимому API (Ollama /api/chat)."""
    url = settings.assistant_llm_url.rstrip("/") + "/api/chat"
    try:
        r = httpx.post(
            url,
            json={
                "model": settings.assistant_llm_model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": 0.3, "num_ctx": 4096,
                            "num_predict": 400},
            },
            timeout=settings.assistant_llm_timeout,
        )
        r.raise_for_status()
        content = ((r.json() or {}).get("message") or {}).get("content") or ""
    except (httpx.HTTPError, ValueError, AttributeError) as e:
        raise LLMUnavailable(str(e)[:200]) from e
    content = content.strip()
    if not content:
        raise LLMUnavailable("empty model content")
    return content[:4000]


def ollama_chat(question: str, context_lines: list[str]) -> str:
    """Вопрос к данным: контекст + вопрос в user-сообщении."""
    messages = [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": "Данные:\n" + "\n".join(context_lines)
                                     + f"\nВопрос: {question}"},
    ]
    return _chat(messages)


def polish(base_text: str, kind: str) -> str:
    """Лёгкая переформулировка черновика локальной моделью.

    Числа, факты и смысл не меняются: модель правит только стиль.
    При недоступности модели вызывающий код оставляет базовый текст.
    """
    messages = [
        {"role": "system", "content": SYS_PROMPT
         + " Переформулируй черновик кратко и по-деловому, одной-двумя "
           "фразами; не меняй числа, факты и смысл."},
        {"role": "user", "content": f"Черновик ({kind}):\n{base_text}"},
    ]
    return _chat(messages)
