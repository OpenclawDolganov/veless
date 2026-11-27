"""Телеметрия SPA (этап B): приём клиентских ошибок PWA.

Анонимный POST (ошибка может случиться до входа), троттлинг по IP
(CLIENT_ERROR_RATE_LIMIT сообщений в минуту), запись в лог
`veles.client_errors` — в JSON-режиме (LOG_JSON=1) уходит в журнал сервера
структурированной записью с request_id.
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Body, HTTPException, Request, status

from .. import rate_limit as rl
from ..config import settings

router = APIRouter(prefix="/telemetry", tags=["telemetry"])
logger = logging.getLogger("veles.client_errors")


@router.post("/client-errors")
def client_error(request: Request, payload: dict = Body(default_factory=dict)):
    ip = request.client.host if request.client else "?"
    over, retry = rl.register_and_check(
        f"telemetry:{ip}", settings.client_error_rate_limit, 60.0)
    if over:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Слишком много сообщений телеметрии",
                            headers={"Retry-After": str(retry)})
    message = str(payload.get("message") or "")[:2000]
    if not message:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Пустое сообщение")
    logger.warning(
        "client-error url=%s source=%s:%s:%s msg=%s stack=%s",
        str(payload.get("url") or "")[:200],
        str(payload.get("source") or "")[:200],
        str(payload.get("lineno") or "")[:10],
        str(payload.get("colno") or "")[:10],
        message,
        str(payload.get("stack") or "")[:2000],
    )
    return {"ok": True}
