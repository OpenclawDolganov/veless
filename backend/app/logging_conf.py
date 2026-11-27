"""Структурированное логирование и сквозной request_id (этап B).

* `request_id_var` — ContextVar, заполняется middleware в main.py (пришедший
  X-Request-ID или сгенерированный); попадает в каждую запись лога.
* LOG_JSON=1 — формат JSON (удобно для journalctl | jq, Loki, ELK);
  по умолчанию остаётся прежний текстовый формат (+ [request_id]).
"""
from __future__ import annotations

import json
import logging
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

TEXT_FMT = "%(asctime)s %(levelname)s [rid:%(request_id)s] %(name)s: %(message)s"


class _CtxFormatter(logging.Formatter):
    """Подмешивает request_id из контекста в запись лога."""

    def format(self, record: logging.LogRecord) -> str:
        record.request_id = request_id_var.get()
        return super().format(record)


class JsonFormatter(_CtxFormatter):
    def format(self, record: logging.LogRecord) -> str:
        record.request_id = request_id_var.get()
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(json_mode: bool = False) -> None:
    """Единый формат для корневого логгера и логгеров uvicorn."""
    formatter: logging.Formatter = JsonFormatter() if json_mode else _CtxFormatter(TEXT_FMT)
    root = logging.getLogger()
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access",
                 "apscheduler.executors.default"):
        lg = logging.getLogger(name)
        for h in lg.handlers:
            h.setFormatter(formatter)
