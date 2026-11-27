"""Автозапуск Ollama-сайдкара при старте веб-приложения (on-prem LLM-контур).

Решение заказчика (docs/AI_ASSISTANT.md): модель Qwen3-4B работает через
Ollama на том же ПК. Чтобы не поднимать сайдкар руками, бэкенд при
ASSISTANT_LLM_AUTOSTART=1 сам запускает `ollama serve`:

* если Ollama уже отвечает на ASSISTANT_LLM_URL — ничего не запускаем
  (статус ``already``: внешний сервис/systemd-юнит/docker-сервис);
* иначе ищем бинарь (OLLAMA_BIN или PATH) и поднимаем дочерний процесс
  с OLLAMA_HOST из ASSISTANT_LLM_URL и профилем под 8 ГБ RAM
  (OLLAMA_NUM_PARALLEL=1, OLLAMA_KEEP_ALIVE=5m — если не заданы снаружи);
* ждём готовности GET /api/version до OLLAMA_AUTOSTART_WAIT секунд;
* при ASSISTANT_LLM_AUTOPULL=1 и отсутствии модели — фоново `ollama pull`.

Деградация мягкая: нет бинаря / не поднялся — приложение работает дальше,
LLM-часть помощника отвечает 503 llm_unavailable (принцип offline-degrades).
При остановке приложения запущенный нами дочерний `ollama serve` гасится.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from urllib.parse import urlparse

import httpx

from .config import get_settings

logger = logging.getLogger("veles.ollama")

_lock = threading.Lock()
_proc: subprocess.Popen | None = None      # дочерний `ollama serve`, если наш
_state: dict = {"status": "idle"}          # последний результат ensure_ollama


def probe(url: str, timeout: float = 1.5) -> bool:
    """Ollama-совместимый API жив? (GET /api/version)"""
    try:
        r = httpx.get(url.rstrip("/") + "/api/version", timeout=timeout)
        return r.status_code == 200
    except httpx.HTTPError:
        return False


def _host_from_url(url: str) -> str:
    """'http://127.0.0.1:11434' → '127.0.0.1:11434' (формат OLLAMA_HOST)."""
    p = urlparse(url)
    return p.netloc or "127.0.0.1:11434"


def find_binary() -> str | None:
    settings = get_settings()
    cand = (settings.ollama_bin or "ollama").strip()
    if os.path.sep in cand:
        return cand if os.path.isfile(cand) and os.access(cand, os.X_OK) else None
    found = shutil.which(cand)
    if found:
        return found
    for p in ("/usr/local/bin/ollama", "/usr/bin/ollama", "/opt/ollama/bin/ollama"):
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def _wait_ready(url: str, wait_s: int, proc: subprocess.Popen | None = None) -> bool:
    deadline = time.time() + max(1, wait_s)
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False                    # процесс умер, ждать бессмысленно
        if probe(url, timeout=1.0):
            return True
        time.sleep(0.5)
    return probe(url, timeout=1.0)


def _autopull(binary: str, host: str, model: str) -> None:
    """Фоновый `ollama pull`, если модели нет в /api/tags (не блокируем старт)."""
    try:
        r = httpx.get(f"http://{host}/api/tags", timeout=5)
        names = {m.get("name") for m in (r.json() or {}).get("models", [])}
        base = model.split(":")[0]
        if model in names or any((n or "").startswith(base + ":") for n in names):
            logger.info("ollama: модель %s уже есть, pull не нужен", model)
            return
        env = dict(os.environ, OLLAMA_HOST=host)
        subprocess.Popen([binary, "pull", model], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        logger.info("ollama: запущен pull модели %s (фон)", model)
    except Exception as e:                   # noqa: BLE001 — автозапуск не должен ронять app
        logger.warning("ollama: autopull не удался: %s", str(e)[:200])


def ensure_ollama() -> dict:
    """Поднять Ollama-сайдкар, если нужно. Возвращает статус-словарь.

    Статусы: ``already`` (внешняя), ``started`` (наш дочерний процесс),
    ``no_binary``, ``failed`` (не поднялся за отведённое время).
    Исключений не бросает — деградация мягкая.
    """
    global _proc, _state
    settings = get_settings()
    url = settings.assistant_llm_url
    with _lock:
        if probe(url):
            _state = {"status": "already", "url": url}
            logger.info("ollama: API уже отвечает на %s — автозапуск не нужен", url)
            return dict(_state)

        binary = find_binary()
        if not binary:
            _state = {"status": "no_binary", "url": url,
                      "detail": f"бинарь '{settings.ollama_bin}' не найден"}
            logger.warning("ollama: %s — LLM-часть помощника будет недоступна (503)",
                           _state["detail"])
            return dict(_state)

        host = _host_from_url(url)
        env = dict(os.environ)
        env.setdefault("OLLAMA_HOST", host)
        env.setdefault("OLLAMA_NUM_PARALLEL", "1")   # профиль под CPU/8 ГБ RAM
        env.setdefault("OLLAMA_KEEP_ALIVE", "5m")    # выгрузка модели в простое
        try:
            _proc = subprocess.Popen(
                [binary, "serve"], env=env,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as e:
            _proc = None
            _state = {"status": "failed", "url": url, "detail": str(e)[:200]}
            logger.warning("ollama: не удалось запустить %s serve: %s", binary, _state["detail"])
            return dict(_state)

        if _wait_ready(url, settings.ollama_autostart_wait, _proc):
            _state = {"status": "started", "url": url, "pid": _proc.pid, "binary": binary}
            logger.info("ollama: сайдкар поднят (pid %s, %s)", _proc.pid, binary)
            if settings.assistant_llm_autopull:
                threading.Thread(
                    target=_autopull, args=(binary, env["OLLAMA_HOST"],
                                            settings.assistant_llm_model),
                    daemon=True, name="ollama-autopull",
                ).start()
            return dict(_state)

        # не поднялся — прибираем за собой
        rc = _proc.poll()
        _state = {"status": "failed", "url": url,
                  "detail": f"не ответил за {settings.ollama_autostart_wait} с"
                            + (f", код выхода {rc}" if rc is not None else "")}
        logger.warning("ollama: автозапуск не удался: %s", _state["detail"])
        _terminate(_proc)
        _proc = None
        return dict(_state)


def _terminate(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    except Exception:                        # noqa: BLE001
        pass


def stop_ollama() -> None:
    """Погасить дочерний `ollama serve`, если запускали мы (внешний не трогаем)."""
    global _proc, _state
    with _lock:
        if _proc is not None:
            logger.info("ollama: останавливаю сайдкар pid %s", _proc.pid)
            _terminate(_proc)
            _proc = None
        _state = {"status": "idle"}


def autostart_state() -> dict:
    """Текущее состояние автозапуска (для /healthz и диагностики)."""
    return dict(_state)
