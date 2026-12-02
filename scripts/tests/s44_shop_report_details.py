"""Workshop production appears as individual journal rows in the report and exports."""
from __future__ import annotations

from io import BytesIO

from openpyxl import load_workbook

from _harness import Suite, run, today, uid


def body(s: Suite) -> None:
    admin = s.client("admin")
    engineer = s.client("engineer")
    names = [uid("shop-a"), uid("shop-b")]
    clients = []
    for name in names:
        password = "test-shop-details-123"
        admin.post("/api/users", json={
            "username": name, "password": password, "full_name": name, "role": "foreman",
        }).raise_for_status()
        clients.append(s.client(name, password))
    owner, other = clients
    catalog = owner.get("/api/rebar/shop/position-catalog").raise_for_status().json()["albums"]
    albums = [a for a in catalog if a["section_id"]][:2]
    positions = [
        owner.get("/api/rebar/shop/positions-search", params={"album_id": a["id"], "limit": 1})
        .raise_for_status().json()["items"][0]
        for a in albums
    ]
    day = today().isoformat()

    def make(client, p, count, shift):
        return client.post("/api/rebar/shop/records", json={
            "record_date": day, "position_id": p["id"], "count": count, "shift": shift,
        }).raise_for_status().json()

    first = make(owner, positions[0], 3, "day")
    report = owner.get("/api/daily-report", params={"on_date": day, "shift": "day"}).raise_for_status().json()
    rid = report["id"]
    second = make(owner, positions[1], 7, "night")
    outsider = make(other, positions[0], 11, "day")

    def details(client):
        report_data = client.get(f"/api/reports/{rid}").raise_for_status().json()
        auto = [item for item in report_data["work_items"] if item["is_auto"] and item["is_shop"]]
        s.eq("Единственная автоматическая работа за день", len(auto), 1)
        return auto[0]

    auto = details(owner)
    rows = auto["shop_records"]
    s.eq("Дневная и ночная записи своего дня включены", [r["id"] for r in rows], [first["id"], second["id"]])
    s.eq("Позиции и альбомы совпадают с журналом",
         [(r["position_id"], r["position_no"], r["album_code"], r["count"]) for r in rows],
         [(p["id"], p["position_no"], p["album_code"], count)
          for p, count in zip(positions, (3, 7))])
    s.near("Объём работы совпадает с суммой выпуска", auto["volume"],
           first["weight"] + second["weight"], 0.1)
    office = details(engineer)
    s.eq("Офис видит те же детали", office["shop_records"], rows)
    s.check("Чужие записи не входят в отчёт", outsider["id"] not in [r["id"] for r in rows])
    night_report = owner.get("/api/daily-report", params={"on_date": day, "shift": "night"}).raise_for_status().json()
    s.check("Ночной отчёт не дублирует дневной выпуск",
            not any(item["shop_records"] for item in night_report["work_items"]))

    for kind in ("shift.xlsx", "full.xlsx"):
        response = owner.get(f"/api/reports/{rid}/{kind}").raise_for_status()
        sheet = load_workbook(BytesIO(response.content), data_only=True).worksheets[0]
        texts = [str(c) for row in sheet.iter_rows(values_only=True) for c in row if c is not None]
        for p in positions:
            s.check(f"{kind}: альбом и позиция в одной строке",
                    any(f"альбом РД {p['album_code']}" in t and f"поз. {p['position_no']}" in t for t in texts))
    html = owner.get(f"/api/reports/{rid}/print").raise_for_status().text
    for p in positions:
        s.check("Печать содержит альбом и позицию", f"альбом РД {p['album_code']}" in html
                and f"поз. {p['position_no']}" in html)

    owner.patch(f"/api/rebar/shop/records/{first['id']}", json={
        "record_date": day, "position_id": positions[0]["id"], "count": 5,
    }).raise_for_status()
    s.eq("Изменённое количество отражено в отчёте", details(owner)["shop_records"][0]["count"], 5)
    owner.delete(f"/api/rebar/shop/records/{first['id']}").raise_for_status()
    s.eq("Удалённая запись исчезла из отчёта", [r["id"] for r in details(owner)["shop_records"]], [second["id"]])
    owner.delete(f"/api/rebar/shop/records/{second['id']}").raise_for_status()
    s.check("После удаления всего выпуска авторабота удалена",
            not any(x["is_auto"] and x["is_shop"]
                    for x in owner.get(f"/api/reports/{rid}").raise_for_status().json()["work_items"]))
    other.delete(f"/api/rebar/shop/records/{outsider['id']}").raise_for_status()


if __name__ == "__main__":
    raise SystemExit(run(Suite("s44", "Позиции выпуска цеха в отчёте"), body))
