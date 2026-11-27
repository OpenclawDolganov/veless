"""Набор 20 — UX (этап D): лента статусов отчёта (timeline: аудит + подписи +
целостность цепочки), доступы, и регрессия контракта ежедневного отчёта
(stages/next_actions — на них строятся помощник и автосохранение)."""
from __future__ import annotations

import pathlib
import sys
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, today  # noqa: E402


def body(s: Suite) -> None:
    pro = s.client("prorab")
    pro2 = s.client("prorab2")
    eng = s.client("engineer")
    anon = s.client()

    from sqlalchemy import select

    # ------------------------------------------------------------------ #
    s.section("лента статусов: создание → подпись → отправка → проверка")
    import os

    backend = pathlib.Path(__file__).resolve().parents[2] / "backend"
    os.environ["DATABASE_URL"] = f"sqlite:///{backend / 'data' / 'test_veles.db'}"
    sys.path.insert(0, str(backend))
    from app.database import SessionLocal
    from app.models import ShiftReport, User, Worker

    with SessionLocal() as db:
        worker_id = db.scalar(select(Worker.id).where(Worker.is_active.is_(True)))
        pro_id = db.scalar(select(User.id).where(User.username == "prorab"))
        # даты, за которые у прораба уже есть отчёты (демо-данные/другие наборы)
        taken = {r.report_date for r in db.scalars(select(ShiftReport).where(
            ShiftReport.foreman_id == pro_id)).all()}
    free = [today() - timedelta(days=k) for k in range(8, 60)
            if (today() - timedelta(days=k)) not in taken]
    assert len(free) >= 2, "нет свободных дат для теста ленты"
    day1 = free[0].isoformat()
    rr = pro.post("/api/reports/rollcall", json={
        "day": day1, "shift": "day",
        "brigade": [{"worker_id": worker_id, "present": True, "hours": 8}]})
    if not s.status("отчёт-1 создан (черновик)", rr, 201):
        return
    rid1 = rr.json()["id"]
    # отправка требует хотя бы одну работу — добавляем тестовую позицию
    wt = pro.get("/api/refs/work-types", params={"limit": 1}).json()["items"][0]
    s.status("работа добавлена в отчёт-1", pro.post(f"/api/reports/{rid1}/work-items", json={
        "work_type_id": wt["id"], "volume": 10, "planned_volume": 10,
        "hours": 4, "section_id": 1, "status": "done",
        "description": "Тестовая работа s20"}), 201)

    tl = pro.get(f"/api/reports/{rid1}/timeline")
    if s.status("timeline черновика 200", tl, 200):
        j = tl.json()
        kinds = [x["kind"] for x in j["items"]]
        s.check("в ленте есть создание/перекличка",
                bool({"create", "rollcall"} & set(kinds)), str(kinds))
        s.eq("report_id в ответе", j["report_id"], rid1)
        s.check("count совпадает с items", j["count"] == len(j["items"]))
        first = j["items"][0]
        s.check("actor первого события — ФИО", bool(first.get("actor")), str(first))
        s.check("ts в ISO-формате", bool(first.get("ts")) and "T" in first["ts"])

    s.status("подпись прораба", pro.post(f"/api/reports/{rid1}/sign", json={}), 200)
    s.status("отправка отчёта", pro.post(f"/api/reports/{rid1}/submit"), 200)
    s.status("проверка офисом", eng.post(f"/api/reports/{rid1}/verify"), 200)

    tl2 = pro.get(f"/api/reports/{rid1}/timeline")
    if s.status("timeline после полного цикла 200", tl2, 200):
        j = tl2.json()
        kinds = [x["kind"] for x in j["items"]]
        for want in ("sign_foreman", "submit", "verify"):
            s.check(f"в ленте есть «{want}»", want in kinds, str(kinds))
        sig = next((x for x in j["items"] if x["kind"] == "sign_foreman"), None)
        if s.check("у подписи есть хэши", sig is not None):
            s.check("data_hash 64 hex", len(sig.get("data_hash") or "") == 64)
            s.check("chain_hash 64 hex", len(sig.get("chain_hash") or "") == 64)
            s.eq("provider simple", sig.get("provider"), "simple")
        s.eq("цепочка подписей цела", j["chain"]["ok"], True)
        ts = [x["ts"] for x in j["items"] if x["ts"]]
        s.check("хронология не убывает", ts == sorted(ts), str(ts))
        verify_item = next((x for x in j["items"] if x["kind"] == "verify"), None)
        s.check("verify — событие офиса с исполнителем",
                bool(verify_item and verify_item.get("actor")), str(verify_item))

    # ------------------------------------------------------------------ #
    s.section("лента статусов: возврат с причиной")
    day2 = free[1].isoformat()
    rr2 = pro.post("/api/reports/rollcall", json={
        "day": day2, "shift": "night",
        "brigade": [{"worker_id": worker_id, "present": True, "hours": 4}]})
    if not s.status("отчёт-2 создан", rr2, 201):
        return
    rid2 = rr2.json()["id"]
    wt2 = pro.get("/api/refs/work-types", params={"limit": 1}).json()["items"][0]
    pro.post(f"/api/reports/{rid2}/work-items", json={
        "work_type_id": wt2["id"], "volume": 5, "planned_volume": 5,
        "hours": 2, "section_id": 1, "status": "done",
        "description": "Тестовая работа s20 (отчёт-2)"})
    pro.post(f"/api/reports/{rid2}/sign", json={})
    s.status("отчёт-2 отправлен", pro.post(f"/api/reports/{rid2}/submit"), 200)
    reason = "Дополнить объёмы по бетону (проверка s20)"
    s.status("возврат на доработку",
             eng.post(f"/api/reports/{rid2}/return", json={"reason": reason}), 200)
    tl3 = pro.get(f"/api/reports/{rid2}/timeline")
    if s.status("timeline возврата 200", tl3, 200):
        items = tl3.json()["items"]
        ret = next((x for x in items if x["kind"] == "return"), None)
        if s.check("в ленте есть возврат", ret is not None):
            s.eq("причина возврата в detail", ret.get("detail"), reason)
        s.check("после возврата лента содержит submit до return",
                [x["kind"] for x in items].index("submit")
                < [x["kind"] for x in items].index("return"))

    # ------------------------------------------------------------------ #
    s.section("доступы ленты")
    s.status("чужой прораб → 403", pro2.get(f"/api/reports/{rid1}/timeline"), 403)
    s.status("аноним → 401", anon.get(f"/api/reports/{rid1}/timeline"), 401)
    s.status("несуществующий отчёт → 404", pro.get("/api/reports/9999999/timeline"), 404)
    s.status("офис видит ленту чужого отчёта", eng.get(f"/api/reports/{rid1}/timeline"), 200)

    # ------------------------------------------------------------------ #
    s.section("регрессия контракта ежедневного отчёта (помощник/автосейв)")
    dr = pro.get("/api/daily-report", params={"on_date": day1, "shift": "day"})
    if s.status("GET /api/daily-report 200", dr, 200):
        d = dr.json()
        for k in ("stages", "next_actions", "totals", "frozen", "deadline",
                  "status", "rollcall", "machinery_items", "material_items"):
            s.check(f"ключ «{k}» на месте", k in d, str(sorted(d.keys())[:12]))
        for st_key in ("rollcall", "works", "machinery", "materials",
                       "timesheet", "signed", "submitted"):
            s.check(f"stages.{st_key} присутствует", st_key in d["stages"])
        s.eq("отправленный отчёт заморожен", d["frozen"], True)
        s.eq("next_actions пуст у отправленного", d["next_actions"], [])

    for c in (pro, pro2, eng, anon):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s20_ux", "UX этапа D: лента статусов, доступы, контракт отчёта"), body))
