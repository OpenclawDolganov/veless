"""Ограничение частоты попыток (этап B): защита логина от перебора и
троттлинг телеметрии SPA.

Хранилище — в памяти процесса (словарь ключ → список меток времени).
Для одиночного сервера (uvicorn, 1 воркер + отдельный юнит планировщика)
этого достаточно; при масштабировании на несколько воркеров нужен общий
бэкенд (Redis) — интерфейс модуля от этого не изменится.
"""
from __future__ import annotations

import threading
import time

_lock = threading.Lock()
_hits: dict[str, list[float]] = {}


def _prune(key: str, now: float, window_s: float) -> list[float]:
    """Список меток key в окне window_s (мутирует хранилище)."""
    lst = [t for t in _hits.get(key, ()) if now - t < window_s]
    _hits[key] = lst
    return lst


def register(key: str) -> None:
    """Зарегистрировать одно событие (например, неудачный вход)."""
    with _lock:
        _hits.setdefault(key, []).append(time.time())


def blocked(key: str, limit: int, window_s: float) -> tuple[bool, int]:
    """True + секунд до разблокировки, если событий key уже >= limit в окне."""
    with _lock:
        lst = _prune(key, time.time(), window_s)
        if limit > 0 and len(lst) >= limit:
            retry = int(window_s - (time.time() - lst[0])) + 1
            return True, max(retry, 1)
        return False, 0


def register_and_check(key: str, limit: int, window_s: float) -> tuple[bool, int]:
    """Зарегистрировать событие и вернуть (превышен лимит, retry_after сек)."""
    register(key)
    return blocked(key, limit, window_s)


def reset(*keys: str) -> None:
    """Сбросить счётчики (например, после успешного входа)."""
    with _lock:
        for k in keys:
            _hits.pop(k, None)


def hits(key: str, window_s: float = 60.0) -> int:
    """Текущее число событий ключа в окне (для тестов/диагностики)."""
    with _lock:
        return len(_prune(key, time.time(), window_s))
