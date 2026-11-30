"""Scope plan and shift facts to a construction or material specification group."""
from contextlib import closing
from io import BytesIO
import sys

from openpyxl import load_workbook
from _harness import Suite, run, uid


def body(s):
    with closing(s.client("engineer")) as eng, closing(s.client("prorab")) as pro:
        albums = eng.get("/api/work-places/albums").raise_for_status().json()["items"]
        a, b = albums[:2]
        base = f"/api/work-places/albums/{a['id']}"
        other = f"/api/work-places/albums/{b['id']}"
        key = uid("RD")
        def make(path, designation, name, **kwargs):
            return eng.post(path + "/constructions", json={
                "name": name, "designation": designation, **kwargs,
            })

        s.status("прораб не редактирует конструкции", pro.post(base + "/constructions",
                 json={"name": "Фундамент", "designation": "Ф-1"}), 403)
        p1 = make(base, key + "-1", "Фундамент").raise_for_status().json()
        p2 = make(base, key + "-2", "Стена").raise_for_status().json()
        p3 = make(base, key + "-3", "Колонна").raise_for_status().json()
        foreign = make(other, key + "-1", "Другая секция").raise_for_status().json()
        s.status("регистр обозначения не создаёт дубликат", make(base, (key + "-1").lower(), "Повтор"), 409)
        s.status("чужая конструкция в группе запрещена", make(base, key + "-G", "Спецификация",
                 is_group=True, member_ids=[p1["id"], foreign["id"]]), 422)
        group = make(base, key + "-G", "Общая спецификация", is_group=True,
                     member_ids=[p1["id"], p2["id"]]).raise_for_status().json()
        detail = eng.get(base).raise_for_status().json()
        by_id = {row["id"]: row for row in detail["constructions"]}
        s.eq("конструкция наследует секцию альбома", by_id[p1["id"]]["section_id"], a["section_id"])
        s.check("объект берётся из альбома", bool(by_id[p1["id"]]["site_id"]))
        s.eq("группа хранит состав", by_id[group["id"]]["member_ids"], sorted([p1["id"], p2["id"]]))

        raw = eng.get(base + "/import/template").raise_for_status().content
        def workbook(invalid=False):
            book = load_workbook(BytesIO(raw))
            for node in (p1, p2):
                book["Работы"].append([key, "Работа " + key, "м3", 14, None, a["code"],
                                       node["name"], node["designation"], "Конструкция"])
            book["Материалы"].append([key, "Материал " + key, "кг", 20, None, a["code"],
                                      group["name"], group["designation"], "Группа"])
            book["Материалы"].append([key, "Материал " + key, "кг", 8, None, a["code"],
                                      "Ростверк", key + "-NEW", "Группа" if invalid else "Конструкция"])
            out = BytesIO()
            book.save(out)
            return {"file": ("test.xlsx", out.getvalue())}

        r = eng.post(base + "/import/preview", files=workbook(invalid=True)).raise_for_status().json()
        s.eq("неизвестная группа блокирует импорт", r["can_apply"], False)
        files = workbook()
        r = eng.post(base + "/import/preview", files=files).raise_for_status().json()
        s.eq("один вид работ и один материал, четыре строки", [r["counts"][k] for k in
             ("new_refs", "create", "new_constructions")], [2, 4, 1])
        s.status("книга с привязками применяется", eng.post(base + "/import/apply",
                 params={"token": r["token"]}, files=files), 200)
        again = eng.post(base + "/import/preview", files=files).raise_for_status().json()
        s.eq("повтор пропускает все строки", again["counts"]["skip"], 4)
        d = eng.get(base).raise_for_status().json()
        works = [x for x in d["boq"] if x["work_type_code"] == key]
        materials = [x for x in d["materials"] if x["code"] == key]
        s.eq("две конструкции имеют один вид работ", {x["construction_id"] for x in works}, {p1["id"], p2["id"]})
        s.eq("материал группы и конструкции — разные строки", len(materials), 2)
        material = next(x for x in materials if x["construction_id"] == group["id"])
        wt = works[0]["work_type_id"]
        s.status("группу нельзя поставить в ВОР", eng.post(base + "/boq", json={
                 "work_type_id": wt, "construction_id": group["id"], "planned_volume": 1}), 422)
        s.status("связанную конструкцию нельзя удалить", eng.delete(base + f"/constructions/{p1['id']}"), 409)

        report = pro.get("/api/daily-report", params={"on_date": "2025-04-11"}).raise_for_status().json()
        path = f"/api/reports/{report['id']}"
        pro.patch(path, json={"album_id": a["id"]}).raise_for_status()
        catalog = pro.get(path + "/catalog").raise_for_status().json()
        entry = next(x for x in catalog["works"] if x["id"] == wt)
        s.eq("каталог содержит обе привязки", {x["construction_id"] for x in entry["scopes"]}, {p1["id"], p2["id"]})
        new_work = {"name": f"Новая работа {key}", "unit_id": works[0]["unit_id"]}
        new_material = {"name": f"Новый материал {key}",
                        "unit_id": next(x["unit_id"] for x in catalog["materials"] if x["id"] == material["material_id"])}
        manual_work = {"reference": new_work, "construction_id": p1["id"], "planned_volume": 6}
        manual_material = {"reference": new_material, "construction_id": group["id"], "planned_quantity": 9}
        s.status("прораб не может добавить вид работ напрямую", pro.post(base + "/boq", json=manual_work), 403)
        s.status("нельзя создать материал для чужой конструкции", eng.put(base + "/materials",
                 json={**manual_material, "construction_id": foreign["id"]}), 422)
        s.status("новый вид работ сохраняется при добавлении в ВОР", eng.post(base + "/boq", json=manual_work), 201)
        s.status("новый материал сохраняется при добавлении в ведомость", eng.put(base + "/materials",
                 json=manual_material), 200)
        s.status("повтор ручного добавления не создаёт дубль", eng.post(base + "/boq",
                 json={**manual_work, "reference": {**new_work, "name": new_work["name"].upper()}}), 409)
        updated = pro.get(path + "/catalog").raise_for_status().json()
        for kind, ref, scope in (("works", new_work, p1["id"]), ("materials", new_material, group["id"])):
            found = next(row for row in updated[kind] if row["name"] == ref["name"])
            s.eq(f"ручная позиция сразу доступна в отчёте: {kind}",
                 found["scopes"], [{"album_id": a["id"], "construction_id": scope}])

        s.status("чужое обозначение нельзя подставить в отчёте", pro.post(path + "/work-items", json={
                 "work_type_id": wt, "construction_id": foreign["id"], "volume": 5}), 422)
        r = pro.post(path + "/work-items", json={
            "work_type_id": wt, "construction_id": p1["id"], "volume": 5}).raise_for_status().json()
        work = r["work_items"][-1]
        fact = pro.get(f"/api/facts/{work['fact_id']}").raise_for_status().json()
        s.eq("факт хранит конструкцию", fact["construction_id"], p1["id"])
        scopes = {x["construction_id"]: x["fact_volume"] for x in
                  eng.get(base).raise_for_status().json()["boq"] if x["work_type_code"] == key}
        s.eq("факт не размножается по разным конструкциям", scopes, {p1["id"]: 5, p2["id"]: 0})
        s.status("нельзя привязать расход к другой конструкции", pro.post(path + "/materials", json={
                 "work_item_id": work["id"], "material_id": material["material_id"],
                 "construction_id": p3["id"], "quantity": 2}), 422)
        r = pro.post(path + "/materials", json={"work_item_id": work["id"], "material_id": material["material_id"],
                     "construction_id": group["id"], "quantity": 2}).raise_for_status().json()
        s.eq("расход привязан к группе конструкций", r["material_items"][-1]["construction_id"], group["id"])
        used = next(x for x in eng.get(base).raise_for_status().json()["materials"]
                    if x["material_id"] == material["material_id"] and x["construction_id"] == group["id"])
        s.eq("расход в отчёте и карточке группы совпадает в единицах справочника", used["used_quantity"], 2)
        usage = eng.post("/api/reports-center/materials/run", json={"filters": {
            "date_from": "2025-04-11", "date_to": "2025-04-11"}}).raise_for_status().json()["rows"]
        s.eq("общая выгрузка материалов содержит расход один раз",
             sum(x["Количество"] for x in usage if x["Материал"] == material["name"]), 2)
        s.status("нельзя исключить конструкцию из группы с расходом", eng.put(base + f"/constructions/{group['id']}",
                 json={"name": group["name"], "designation": group["designation"], "is_group": True,
                       "member_ids": [p2["id"], p3["id"]]}), 409)
        book = load_workbook(BytesIO(pro.get(path + "/shift.xlsx").raise_for_status().content), read_only=True)
        cells = [str(cell) for row in book.active.values for cell in row if cell is not None]
        book.close()
        s.check("выгрузка содержит конструкцию работы и обозначение группы",
                any(p1["designation"] in c for c in cells) and any(group["designation"] in c for c in cells))
        r = pro.patch(path, json={"album_id": b["id"]}).raise_for_status().json()
        s.eq("смена альбома в шапке не переносит факт с конструкцией", r["work_items"][-1]["album_id"], a["id"])


if __name__ == "__main__":
    sys.exit(run(Suite("s30_album_constructions", "Конструкции и группы альбомов РД"), body))
