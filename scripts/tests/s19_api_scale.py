"""Набор 19 — масштабируемость и API (этап C): алиас /api/v1 с заголовком
версии, delta-синхронизация справочников (since/server_time), стриминговый
XLSX (write-only), CI/CD-артефакты, дедупликация маршрутов main.py."""
from __future__ import annotations

import io
import os
import pathlib
import sys
from datetime import datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, uid  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
TEST_DB = BACKEND / "data" / "test_veles.db"


def body(s: Suite) -> None:
    sys.path.insert(0, str(BACKEND))
    os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB}"

    # ------------------------------------------------------------------ #
    s.section("алиас /api/v1: тот же контракт, версия в заголовке")
    anon = s.client()
    r = anon.post("/api/v1/auth/login",
                  json={"username": "prorab", "password": "demo123"})
    if not s.status("POST /api/v1/auth/login 200", r, 200):
        return
    tok = r.json()["access_token"]
    pro = s.client("prorab")

    v1 = anon.get("/api/v1/health")
    if s.status("GET /api/v1/health 200", v1, 200):
        s.eq("v1 health: status ok", v1.json()["status"], "ok")
        s.eq("заголовок X-API-Version: v1", v1.headers.get("x-api-version"), "v1")
    v0 = anon.get("/api/health")
    s.eq("заголовок X-API-Version: v0 на прежнем контуре",
         v0.headers.get("x-api-version"), "v0")

    a = pro.get("/api/refs/units").json()
    b = pro.get("/api/v1/refs/units", headers={}).json()
    s.eq("v1 отдаёт те же данные (units total)", b.get("total"), a.get("total"))
    s.eq("v1 login-контур совместим (landing в payload)",
         r.json()["user"]["role"], "foreman")

    nf = anon.get("/api/v1/нет-такого")
    s.status("неизвестный /api/v1/* → 404", nf, 404)
    s.check("404 для API — JSON, не SPA-страница",
            nf.headers.get("content-type", "").startswith("application/json"),
            nf.headers.get("content-type"))

    oa = anon.get("/api/openapi.json")
    if s.status("openapi.json 200", oa, 200):
        paths = list(oa.json()["paths"].keys())
        s.check("v1-маршруты скрыты из OpenAPI (нет дублей схемы)",
                not any(p.startswith("/api/v1") for p in paths))
        s.check("прежние /api-пути в схеме", "/api/health" in paths)
    s.status("Swagger UI на /api/docs жив", anon.get("/api/docs"), 200)

    # ------------------------------------------------------------------ #
    s.section("дельта-синхронизация справочников (since / server_time)")
    eng = s.client("engineer")
    lst = eng.get("/api/refs/units")
    lj = lst.json()
    t0 = lj.get("server_time")
    s.check("server_time в ответе списка", bool(t0), str(t0))
    s.eq("без since — delta False", lj.get("delta"), False)

    name1, name2 = uid("ед"), uid("ед")
    cu = eng.post("/api/refs/units", json={"data": {"name": name1}})
    if not s.status("unit создан", cu, 201):
        return
    upk = cu.json()["id"]
    d1 = eng.get("/api/refs/units", params={"since": t0}).json()
    s.eq("since=server_time → delta True", d1.get("delta"), True)
    s.check("новая запись попала в дельту",
            any(x["id"] == upk for x in d1["items"]), str([x["id"] for x in d1["items"]]))
    eng.patch(f"/api/refs/units/{upk}", json={"data": {"name": name2}})
    d2 = eng.get("/api/refs/units", params={"since": t0}).json()
    s.check("изменённая запись тоже в дельте",
            any(x["id"] == upk and x["name"] == name2 for x in d2["items"]))
    future = (datetime.fromisoformat(t0) + timedelta(days=1)).isoformat()
    d3 = eng.get("/api/refs/units", params={"since": future})
    if s.status("since=будущее → 200", d3, 200):
        s.eq("в дельте будущего пусто", d3.json()["items"], [])
    s.status("since=мусор → 422",
             eng.get("/api/refs/units", params={"since": "не-дата"}), 422)
    tz = (datetime.fromisoformat(t0) - timedelta(hours=6)).replace(
        tzinfo=None).isoformat() + "+06:00"
    d4 = eng.get("/api/refs/units", params={"since": tz})
    s.status("since с часовым поясом принимается (→ UTC)", d4, 200)
    wk = eng.get("/api/refs/workers", params={"since": t0, "limit": 5})
    s.status("workers: since игнорируется, список отдаётся", wk, 200)
    s.status("unit удалён (чистота)", eng.delete(f"/api/refs/units/{upk}"), 200)

    # ------------------------------------------------------------------ #
    s.section("стриминговый XLSX (write-only): generic_table")
    from openpyxl import load_workbook

    from app.services.exports import generic_table

    rows = [[f"стр-{i}", i, i * 1.5] for i in range(5000)]
    blob = generic_table("Тест/стрим*отчёт", ["Колонка", "№", "Число"], rows,
                         subtitle="этап C")
    s.check("xlsx-байты (PK-магия, размер > 2 КБ)",
            blob[:2] == b"PK" and len(blob) > 2000, f"{blob[:2]} {len(blob)}")
    wb = load_workbook(io.BytesIO(blob))
    ws = wb.active
    s.eq("имя листа санитизировано (без / и *)", ws.title.count("/") + ws.title.count("*"), 0)
    s.eq("строк: 5 (шапка) + 5000 данных", ws.max_row, 5005)
    s.check("фирменная шапка на месте", str(ws["A1"].value or "").startswith("ВЕЛЕССТРОЙМОНТАЖ"))
    s.eq("подзаголовок", ws["A2"].value, "этап C")
    s.eq("заголовки таблицы в 5-й строке", [c.value for c in ws[5]],
         ["Колонка", "№", "Число"])
    s.eq("первая строка данных", [c.value for c in ws[6]][:2], ["стр-0", 0])
    s.eq("freeze под шапкой", ws.freeze_panes, "A6")
    s.eq("альбомная ориентация", ws.page_setup.orientation, "landscape")

    # интеграция: экспорт центра отчётов по-прежнему XLSX (GET /{code}/export)
    ex = eng.get("/api/reports-center/work_journal/export", params={"fmt": "xlsx"})
    s.check("экспорт центра отчётов — валидный XLSX",
            ex.status_code == 200 and ex.content[:2] == b"PK" and len(ex.content) > 2000,
            f"{ex.status_code} {ex.headers.get('content-type')} {len(ex.content)}")

    # ------------------------------------------------------------------ #
    s.section("main.py: маршруты без дублей (регрессия дедупликации)")
    from app.main import app

    from collections import Counter
    def routes_with_prefix(routes, prefix=""):
        # FastAPI 0.165 keeps included routers as nested entries instead of
        # flattening them into app.routes. Count actual routes in both forms.
        for route in routes:
            if hasattr(route, "original_router"):
                yield from routes_with_prefix(route.original_router.routes,
                                              prefix + route.include_context.prefix)
            else:
                yield (prefix + route.path, tuple(sorted(getattr(route, "methods", None) or [])))

    cnt = Counter(routes_with_prefix(app.routes))
    for p, m in (("/api/health", "GET"), ("/health", "GET"), ("/healthz", "GET"),
                 ("/api/auth/login", "POST"), ("/api/v1/auth/login", "POST"),
                 ("/api/refs/{resource}", "GET"), ("/api/refs/{resource}", "POST"),
                 ("/api/v1/refs/{resource}", "GET")):
        s.eq(f"маршрут {m} {p} зарегистрирован один раз", cnt.get((p, (m,)), 0), 1)

    # ------------------------------------------------------------------ #
    s.section("CI/CD-артефакты")
    ci = ROOT / ".github" / "workflows" / "ci.yml"
    if s.check("ci.yml существует", ci.exists()):
        t = ci.read_text(encoding="utf-8")
        for needle, what in (("postgres:16", "сервис PostgreSQL 16"),
                             ("alembic upgrade head", "миграции на PG"),
                             ("run_tests.sh", "полный прогон на SQLite"),
                             ("python-version: \"3.11\"", "Python 3.11"),
                             ("VELES_BUILD_FRONTEND", "сборка фронтенда"),
                             ("s01_auth_rbac", "контрольные наборы на PG")):
            s.check(f"ci.yml: {what}", needle in t)
    rel = ROOT / ".github" / "workflows" / "release.yml"
    if s.check("release.yml существует", rel.exists()):
        t = rel.read_text(encoding="utf-8")
        for needle, what in (("tags:", "запуск по тегу"),
                             ("npm run build", "сборка фронтенда"),
                             ("tar czf", "комплект tar.gz"),
                             ("sha256sum", "контрольная сумма"),
                             ("upload-artifact", "артефакт релиза")):
            s.check(f"release.yml: {what}", needle in t)
    req = (BACKEND / "requirements.txt").read_text(encoding="utf-8")
    s.check("psycopg2 в зависимостях (контур PostgreSQL)", "psycopg2" in req)

    for c in (anon, pro, eng):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s19_api_scale",
                       "Этап C: /api/v1, delta-sync справочников, стриминг XLSX, CI"), body))
