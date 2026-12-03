"""Расширенная проверка здоровья: БД, хранилище (filesystem/MinIO), Redis, диск.

`GET /health` → 200 `{"status":"ok", components:{...}}`, при сбое любого
компонента — 503. Простой `GET /api/health` сохранён без изменений.
Функции проверок выделены, чтобы тесты могли проверить ветку сбоя напрямую.
"""
from __future__ import annotations

import os
import shutil
import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from ..config import settings
from ..database import engine

router = APIRouter(tags=["health"])


def check_db() -> dict:
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def check_storage() -> dict:
    if settings.storage_backend == "minio":
        try:
            from minio import Minio

            client = Minio(settings.minio_endpoint,
                           access_key=settings.minio_access_key,
                           secret_key=settings.minio_secret_key,
                           secure=settings.minio_secure,
                           http_timeout=3)
            ok = client.bucket_exists(settings.minio_bucket)
            return {"ok": bool(ok), "backend": "minio",
                    **({} if ok else {"error": "бакет недоступен"})}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "backend": "minio", "error": f"{type(e).__name__}: {e}"}
    try:
        os.makedirs(settings.storage_dir, exist_ok=True)
        probe = os.path.join(settings.storage_dir, ".health_probe")
        with open(probe, "wb") as f:
            f.write(b"ok")
        os.remove(probe)
        return {"ok": True, "backend": "filesystem"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "backend": "filesystem", "error": f"{type(e).__name__}: {e}"}


def check_redis() -> dict:
    if settings.celery_task_always_eager:
        return {"ok": True, "note": "CELERY_TASK_ALWAYS_EAGER=1 — Redis не требуется"}
    if not settings.redis_enabled:
        return {"ok": True, "note": "REDIS_ENABLED=0 — брокер не задействован"}
    try:
        import redis as redis_lib

        r = redis_lib.Redis.from_url(settings.redis_url, socket_timeout=2,
                                     socket_connect_timeout=2)
        r.ping()
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def check_disk() -> dict:
    try:
        du = shutil.disk_usage(settings.storage_dir or "/")
        free_gb = round(du.free / 1024 ** 3, 1)
        return {"ok": free_gb > 0.5, "free_gb": free_gb}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


@router.get("/healthz")
def healthz() -> JSONResponse:
    """Алиас /health для nginx/uptime-мониторов (та же семантика 200/503)."""
    return health()


@router.get("/health")
def health() -> JSONResponse:
    components = {"db": check_db(), "storage": check_storage(),
                  "redis": check_redis(), "disk": check_disk()}
    ok = all(c.get("ok") for c in components.values())
    payload = {
        "status": "ok" if ok else "degraded",
        "uptime_seconds": round(time.time() - _STARTED, 1),
    }
    if settings.environment != "production":
        # детали компонентов и версии — только для дев-стенда / /healthz с localhost;
        # сообщения об ошибках чекеров могут содержать пути и строки подключения
        payload["app"] = settings.app_name
        payload["version"] = settings.app_version
        payload["components"] = components
    elif not ok:
        # наружу — только имена проблемных компонентов без деталей
        payload["failing"] = [k for k, c in components.items() if not c.get("ok")]
    if settings.assistant_llm_autostart and settings.environment != "production":
        # информационно: состояние автозапуска Ollama-сайдкара (не влияет на status)
        from ..ollama_autostart import autostart_state
        payload["ollama"] = autostart_state()
    return JSONResponse(payload, status_code=200 if ok else 503)


_STARTED = time.time()
