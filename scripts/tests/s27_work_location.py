"""Cross-module regression checks for a single object-tree work location."""
import csv
import io
import sys
from datetime import date, timedelta

from openpyxl import load_workbook

from _harness import Suite, run, uid


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node["children"])


def body(s):
    pro, eng, admin = s.client("prorab"), s.client("engineer"), s.client("admin")
    day = (date.today() - timedelta(days=400)).isoformat()
    marker = uid("place")
    tree = eng.get("/api/object-tree", params={"with_stats": False}).json()
    nodes = list(walk(tree["tree"]))
    album = next(node for node in nodes if node["type"] == "album" and node["code"] == "КЖ-15.4")
    section = next(node for node in nodes if node["type"] == "section" and node["id"] == album["section_id"])
    aid, sid, zid = album["id"], section["id"], section["zone_id"]
    other = next(node for node in nodes if node["type"] == "section" and node["id"] != sid)
    r = pro.get("/api/daily-report", params={"on_date": day}).raise_for_status().json()
    path = f"/api/reports/{r['id']}"
    location = {"section_id": sid, "album_id": aid, "zone_id": zid}
    types = eng.get("/api/refs/work-types").json()["items"]
    work_type = next(t["id"] for t in types if not t["is_concrete"] and not t["is_shop"])
    concrete_type = next(t["id"] for t in types if t["is_concrete"])
    worker = eng.get("/api/refs/workers", params={"limit": 1}).json()["items"][0]["id"]
    try:
        s.status("несовместимые секция и альбом отклоняются", pro.patch(path, json={
            **location, "section_id": other["id"]}), 422)
        r = pro.patch(path, json={"album_id": aid}).raise_for_status().json()
        s.eq("сервер дополняет родителей альбома", {k: r[k] for k in location}, location)
        s.check("путь содержит зону, секцию и альбом",
                r["work_place_path"].endswith("Основное здание → Секция 2 → КЖ-15.4"))
        r = pro.post(path + "/rollcall", json={"worker_id": worker}).raise_for_status().json()
        s.eq("новый сотрудник наследует альбом", r["rollcall"][0]["album_id"], aid)
        r = pro.post(path + "/work-items", json={"work_type_id": work_type, "volume": 1, "description": marker}).raise_for_status().json()
        inherited = r["work_items"][0]
        r = pro.post(path + "/work-items", json={
            "work_type_id": work_type, "volume": 1, "album_id": aid, "description": marker}).raise_for_status().json()
        explicit = next(x for x in r["work_items"] if x["id"] != inherited["id"])

        r = pro.patch(path, json={"section_id": None, "album_id": None, "zone_id": zid}).raise_for_status().json()
        s.eq("зона может быть местом без секции и альбома", (r["zone_id"], r["section_id"], r["album_id"]),
             (zid, None, None))
        rows = {x["id"]: x for x in r["work_items"]}
        s.eq("наследуемая работа обновилась", rows[inherited["id"]]["album_id"], None)
        s.eq("место сотрудника обновилось", (r["rollcall"][0]["album_id"], r["rollcall"][0]["zone_id"]),
             (None, zid))
        s.eq("явное место работы сохранилось", rows[explicit["id"]]["album_id"], aid)
        fact = pro.get(f"/api/facts/{inherited['fact_id']}").raise_for_status().json()
        s.eq("связанный факт обновился", fact["work_place_path"], r["work_place_path"])

        filt = {"date_from": day, "date_to": day, "album_id": aid, "foreman_id": r["foreman_id"]}
        run_path = "/api/reports-center/work_journal"
        selected = eng.post(run_path + "/run", json={"filters": filt}).raise_for_status().json()
        s.eq("журнал отбирает только факт выбранного альбома", [x["ID"] for x in selected["rows"]],
             [explicit["fact_id"]])
        csv_rows = list(csv.DictReader(io.StringIO(
            eng.get(run_path + "/export", params={**filt, "fmt": "csv"}).raise_for_status().content.decode("utf-8-sig")), delimiter=";"))
        s.eq("CSV сохраняет место из предпросмотра", [x["Место работ"] for x in csv_rows],
             [x["Место работ"] for x in selected["rows"]])

        r = pro.patch(path, json={"section_id": None, "album_id": None, "zone_id": None}).raise_for_status().json()
        s.eq("место очищается", r["work_place_path"], "")
        before = eng.get("/api/concrete/summary").raise_for_status().json()
        pro.post(path + "/work-items", json={"work_type_id": concrete_type, "volume": 3}).raise_for_status()
        after = eng.get("/api/concrete/summary").raise_for_status().json()
        s.eq("бетон без места не разносится по конструкциям", after["items"], before["items"])
        s.near("бетон без места виден отдельно", after["unallocated"] - before["unallocated"], 3, 0.02)

        found = eng.get("/api/concrete", params={"album_id": aid}).raise_for_status().json()
        s.check("выбранный альбом имеет конструкции", bool(found["items"]))
        no_match = {"album_id": aid, "search": "ZZ inexistente ZZZ", "only_incomplete": True}
        s.eq("поиск конструкций применён", eng.get("/api/concrete", params=no_match).json()["count"], 0)
        xlsx = eng.get("/api/concrete/export", params=no_match).raise_for_status()
        book = load_workbook(io.BytesIO(xlsx.content), read_only=True)
        s.check("XLSX не содержит исключённых поиском строк", not any(
            album["code"] in row for sheet in book for row in sheet.values))
        book.close()

        positions = eng.get("/api/rebar/positions", params={"album_id": aid}).raise_for_status().json()
        zone_positions = eng.get("/api/rebar/positions", params={"zone_id": zid}).raise_for_status().json()
        s.check("зона выбирает подчинённые позиции", zone_positions["total"] > positions["total"] > 0)
        report = eng.post("/api/reports-center/rebar_registry/run",
                          json={"filters": {"album_id": aid}}).raise_for_status().json()
        s.eq("центр отчётов и свод арматуры согласованы", report["count"], positions["total"])
        period = {"date_from": "2020-01-01", "date_to": date.today().isoformat(), "album_id": aid}
        progress_path = "/api/rebar/shop/progress"
        old = eng.get(progress_path, params=period).raise_for_status().json()["items"][0]
        s.check("rename fixture: есть объём, связанный с альбомом", old["period_weight"] > 0)
        album_path = f"/api/work-places/albums/{aid}"
        album_before = eng.get(album_path).raise_for_status().json()
        editable = {key: album_before[key] for key in ("code", "name", "section_id", "former_codes",
                                                       "kind", "issued_at", "sort_order", "is_active")}
        try:
            eng.patch(album_path, json={**editable, "code": "КЖ-9090.1"}).raise_for_status()
            renamed = eng.get(progress_path, params=period).raise_for_status().json()["items"][0]
            s.eq("прогресс цеха показывает новый шифр", renamed["code"], "КЖ-9090.1")
            s.eq("объём цеха остаётся у того же альбома", renamed["period_weight"], old["period_weight"])
        finally:
            eng.patch(album_path, json=editable).raise_for_status()
    finally:
        current = pro.get(path)
        if current.is_success:
            for item in current.json()["work_items"]:
                if not item["is_auto"]:
                    pro.delete(f"{path}/work-items/{item['id']}").raise_for_status()
            admin.delete(path).raise_for_status()
        pro.close()
        eng.close()
        admin.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s27_work_location", "Место выполнения работ по древу объекта"), body))
