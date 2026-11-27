"""Набор 14 — мониторинг и алерты (Задача 3): /health, /metrics, Sentry-условие."""
from __future__ import annotations

import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run  # noqa: E402

BACKEND = pathlib.Path(__file__).resolve().parents[2] / "backend"


def body(s: Suite) -> None:
    anon = s.client()
    eng = s.client("engineer")

    # ------------------------------------------------------------------ #
    s.section("GET /health")
    r = anon.get("/health")
    if not s.status("/health 200 (анонимно, как для мониторинга)", r, 200):
        return
    j = r.json()
    s.eq("status ok", j["status"], "ok")
    for comp in ("db", "storage", "redis", "disk"):
        s.check(f"компонент {comp} ok", j["components"][comp].get("ok") is True,
                str(j["components"][comp]))
    s.check("uptime присутствует", j.get("uptime_seconds") is not None)
    ra = anon.get("/api/health")
    s.status("прежний /api/health не тронут", ra, 200)
    rz = anon.get("/healthz")
    if s.status("alias /healthz 200 (мониторинг/LB)", rz, 200):
        zj = rz.json()
        s.eq("payload /healthz совпадает по составу с /health", set(zj), set(j))
        s.eq("/healthz status ok", zj["status"], "ok")

    # ------------------------------------------------------------------ #
    s.section("GET /metrics (Prometheus)")
    m = anon.get("/metrics")
    if s.status("/metrics 200", m, 200):
        s.check("content-type Prometheus", "text/plain" in m.headers.get("content-type", ""),
                m.headers.get("content-type", ""))
        s.check("есть http-метрики", "http_request_duration_seconds_bucket" in m.text
                or "http_requests_total" in m.text, m.text[:120])
        s.check("есть python/runtime-метрики", "python_gc_objects_collected_total" in m.text)

    # ------------------------------------------------------------------ #
    s.section("ветка сбоя: 503 при нерабочей БД")
    sys.path.insert(0, str(BACKEND))
    try:
        from app.routers import health as h

        good = h.check_db()
        s.check("check_db ok на живой БД", good.get("ok") is True, str(good))
        import sqlalchemy as sa

        bad_engine = sa.create_engine("sqlite:////tmp/veles_no_such_dir_x/db.sqlite")
        orig = h.engine
        h.engine = bad_engine
        try:
            bad = h.check_db()
            s.check("check_db ловит сбой", bad.get("ok") is False and "error" in bad, str(bad))
        finally:
            h.engine = orig
        s.check("check_storage filesystem ok", h.check_storage().get("ok") is True)
        s.check("check_disk ok", h.check_disk().get("ok") is True)
    except Exception as exc:  # noqa: BLE001
        s.check("компонентные проверки импортируются", False,
                f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------ #
    s.section("Sentry инициализируется только при DSN")
    try:
        from app.config import settings as st

        s.check("по умолчанию SENTRY_DSN пуст", st.sentry_dsn == "", st.sentry_dsn)
        import importlib

        sentry_loaded = "sentry_sdk" in sys.modules
        s.check("sentry_sdk не импортирован без DSN", not sentry_loaded,
                "модуль загружен — проверить условную инициализацию в main.py")
        importlib.import_module("app.main")  # повторный импорт не должен включить Sentry
        s.check("после импорта app.main без DSN sentry не активен",
                "sentry_sdk" not in sys.modules
                or not getattr(sys.modules["sentry_sdk"], "Hub", None)
                or not sys.modules["sentry_sdk"].is_initialized())
    except Exception as exc:  # noqa: BLE001
        s.check("проверка Sentry выполнима", False, f"{type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------ #
    s.section("алерт-скрипт")
    import subprocess

    import tempfile

    state_fd, state_path = tempfile.mkstemp(prefix="veles_alert_state_")
    os.close(state_fd)
    os.unlink(state_path)  # скрипт создаст сам
    env = {"PATH": "/usr/bin:/bin", "VELES_BASE_URL": "http://127.0.0.1:1",
           "VELES_ALERT_STATE": state_path}
    p = subprocess.run([sys.executable, str(pathlib.Path(__file__).resolve().parents[2]
                                            / "scripts" / "telegram_alert.py"), "--once"],
                       capture_output=True, text=True, env=env, timeout=60)
    s.eq("сбой цели → код 2", p.returncode, 2)
    s.check("dry-run без токена пишет в лог", "dry-run" in (p.stdout + p.stderr),
            (p.stdout + p.stderr)[:200])

    for c in (anon, eng):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s14_infra_monitoring",
                       "Мониторинг: /health, /metrics, ветка 503, Sentry, алерты"), body))
