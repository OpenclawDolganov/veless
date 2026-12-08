"""Album quantities and daily reports in the existing specialist registers."""
from contextlib import closing
import sys

from _harness import Suite, run, uid


def body(s):
    with closing(s.client("engineer")) as eng, closing(s.client("prorab")) as pro:
        album = eng.get("/api/work-places/albums").raise_for_status().json()["items"][0]
        aid = album["id"]
        base = f"/api/work-places/albums/{aid}"
        key = uid("RD")
        node = eng.post(base + "/constructions", json={
            "name": f"Фундамент {key}", "designation": key,
        }).raise_for_status().json()
        units = {u["name"]: u["id"] for u in eng.get("/api/refs/units").raise_for_status().json()["items"]}

        def get(path, **params):
            return eng.get(f"/api/{path}", params=params).raise_for_status().json()

        def material(name, unit, qty):
            return eng.put(base + "/materials", json={
                "construction_id": node["id"], "planned_quantity": qty,
                "reference": {"name": f"{name} {key}", "unit_id": units[unit]},
            }).raise_for_status().json()

        def concrete_row():
            return get("concrete", album_id=aid, search=key)["items"][0]

        def rebar_row():
            return get("rebar/positions", album_id=aid, search=key)["items"][0]

        old_concrete = get("concrete/summary")["totals"]["volume"]
        old_rebar = get("rebar/kpi")["planned"]
        detailed = get("rebar/positions", album_id=aid)["items"][0]
        old_inst = detailed["installed_weight"]
        old_shop_inst = next(x["installed"] for x in get("rebar/shop/progress")["items"]
                             if x["album_id"] == aid)
        material("Бетон В30", "м3", 12.5)
        rebar = material("Арматура А500", "т", 2.25)
        material("Песок", "м3", 77)
        wts = get("refs/work-types")["items"]
        concrete = next(x for x in wts if x["is_concrete"])
        steel = next(x for x in wts if x["code"] == "WT-06")
        eng.post(base + "/boq", json={"work_type_id": concrete["id"],
                 "construction_id": node["id"], "planned_volume": 14}).raise_for_status()
        s.eq("проект конструкции не складывает работу и материал", concrete_row()["volume"], 12.5)
        s.near("карточка бетона включает план РД", get("concrete/summary")["totals"]["volume"], old_concrete + 12.5, 0.01)
        s.eq("тонны арматуры переводятся в кг", rebar_row()["planned_weight"], 2250)
        s.near("карточка арматуры включает план РД", get("rebar/kpi")["planned"], old_rebar + 2250, 0.1)
        detail = get(f"work-places/albums/{aid}")
        s.near("карточка альбома согласована со сводом бетона", detail["concrete_volume"],
               get("concrete", album_id=aid, limit=5000)["totals"]["volume"], 0.01)
        s.near("карточка альбома согласована со сводом арматуры", detail["rebar_planned"],
               get("rebar/positions", album_id=aid, limit=3000)["totals"]["planned"], 0.1)
        tree = get("object-tree")
        def nodes(items):
            for item in items:
                yield item
                yield from nodes(item.get("children", []))
        tree_album = next(x for x in nodes(tree["tree"] + tree["unattached"])
                          if x["type"] == "album" and x["id"] == aid)
        s.eq("древо показывает тот же план по бетону", tree_album["concrete_volume"], detail["concrete_volume"])
        s.eq("древо показывает тот же план по арматуре", tree_album["rebar_planned"], detail["rebar_planned"])
        registry = eng.post("/api/reports-center/rebar_registry/run", json={
            "filters": {"album_id": str(aid)},
        }).raise_for_status().json()["rows"]
        s.check("реестр центра отчётов содержит новую позицию",
                any(row["Элемент"] == key and row["Объём работ по РД (кг)"] == 2250 for row in registry))

        selected = eng.post("/api/reports-center/rebar_registry/run", json={
            "filters": {"album_id": str(aid)}, "columns": ["Элемент", "План, кг"],
        }).raise_for_status().json()
        s.eq("старый выбор столбца возвращает новые подписи и прежние объёмы", selected["rows"],
             [{"Элемент": row["Элемент"], "Объём работ по РД (кг)": row["Объём работ по РД (кг)"]}
              for row in registry])
        exported = eng.get("/api/reports-center/rebar_registry/export", params={
            "album_id": aid, "fmt": "csv", "columns": "Элемент,План, кг",
        }).raise_for_status().content.decode("utf-8-sig")
        s.check("старый выбор столбца в CSV отдаёт новую подпись и объём",
                "Объём работ по РД (кг)" in exported and "2250" in exported)

        report = pro.get("/api/daily-report", params={"on_date": "2025-04-12"}).raise_for_status().json()
        report_path = f"/api/reports/{report['id']}"
        pro.patch(report_path, json={"album_id": aid}).raise_for_status()

        def work(wt, **extra):
            response = pro.post(report_path + "/work-items", json={
                "work_type_id": wt["id"], "construction_id": node["id"], **extra,
            }).raise_for_status().json()
            return response["work_items"][-1]["id"]

        initial_poured = concrete_row()["poured_volume"]
        concrete_work = work(concrete, volume=5)
        steel_work = work(steel, volume=0.12)
        detail_work = work(steel, volume=0, rebar_items=[{"position_id": detailed["id"],
                           "count": 1, "length": 2, "weight_per_meter": 3}])
        s.eq("бетон из отчёта отнесён к выбранной конструкции", concrete_row()["poured_volume"], initial_poured + 5)
        s.eq("масса монтажа из работы в тоннах", rebar_row()["installed_weight"], 120)
        registry = eng.post("/api/reports-center/rebar_registry/run", json={
            "filters": {"album_id": aid},
        }).raise_for_status().json()["rows"]
        s.check("реестр центра отчётов содержит факт монтажа",
                any(row["Элемент"] == key and row["Смонтировано, кг"] == 120 for row in registry))
        s.near("деталь отчёта добавляет вес к позиции спецификации",
               get(f"rebar/positions/{detailed['id']}")["installed_weight"], old_inst + 6, 0.001)
        s.near("деталь отчёта сохранена в прогрессе цеха",
               next(x["installed"] for x in get("rebar/shop/progress")["items"] if x["album_id"] == aid),
               old_shop_inst + 120 + 6, 0.1)
        existing = pro.patch(report_path + f"/work-items/{detail_work}", json={
            "work_type_id": steel["id"], "rebar_items": [],
        }).raise_for_status().json()
        s.eq("пустой список старого клиента сохраняет позиции", len(next(x for x in existing["work_items"]
             if x["id"] == detail_work)["rebar_items"]), 1)
        response = pro.patch(report_path + f"/work-items/{detail_work}", json={
            "work_type_id": steel["id"], "construction_id": node["id"], "album_id": aid,
            "inherits_place": False, "volume": 0, "rebar_items": [], "clear_rebar_items": True,
        }).raise_for_status().json()
        s.eq("удаление последней позиции сохраняется", next(x for x in response["work_items"]
             if x["id"] == detail_work)["rebar_items"], [])
        s.near("удаление позиции пересчитывает монтаж", get(f"rebar/positions/{detailed['id']}")["installed_weight"], old_inst, 0.001)
        for wid in (concrete_work, steel_work, detail_work):
            pro.delete(report_path + f"/work-items/{wid}").raise_for_status()
        s.eq("удалённый факт бетона исчезает", concrete_row()["poured_volume"], initial_poured)
        s.eq("удалённый монтаж исчезает", rebar_row()["installed_weight"], 0)
        s.near("прогресс цеха обновляется после удаления детали",
               next(x["installed"] for x in get("rebar/shop/progress")["items"] if x["album_id"] == aid),
               old_shop_inst, 0.1)
        rebar = next(x for x in rebar if x["name"] == f"Арматура А500 {key}")
        eng.delete(base + f"/materials/{rebar['material_id']}", params={
            "construction_id": node["id"],
        }).raise_for_status()
        s.eq("удалённый материал исчезает из свода", get("rebar/positions", search=key)["total"], 0)

        # Both specialist forms post to the album's real material plan.
        plan_path = base + "/specialty-plan"
        mark = uid("PLAN")
        payload = {"kind": "concrete", "grade": "B45", "quantity": 7.25,
                   "construction": {"name": "Плита " + mark, "designation": mark}}
        s.status("прораб не может изменить проект", pro.post(plan_path, json=payload), 403)
        s.status("ошибка материала откатывает создание конструкции",
                 eng.post(plan_path, json={**payload, "grade": ""}), 422)
        new_node = eng.post(plan_path, json=payload).raise_for_status().json()
        new_id = new_node["id"]
        s.eq("бетон из формы виден в своде", get("concrete", album_id=aid, search=mark)["items"][0]["volume"], 7.25)
        steel_plan = {"kind": "rebar", "grade": "A500", "diameter": 16,
                      "quantity": 10, "construction_id": new_id}
        eng.post(plan_path, json=steel_plan).raise_for_status()
        s.status("повтор той же позиции не удваивает план", eng.post(plan_path, json=steel_plan), 409)
        eng.post(plan_path, json={"kind": "detail", "name": "Каркас " + mark,
                                "quantity": 25, "construction_id": new_id}).raise_for_status()
        s.eq("арматура и деталь видны в своде", sorted(row["planned_weight"] for row in
             get("rebar/positions", album_id=aid, search=mark)["items"]), [10, 25])
        choices = pro.get(report_path + f"/constructions/{new_id}/rebar").raise_for_status().json()
        s.eq("в работе доступны арматура и деталь конструкции", len(choices["materials"]), 2)
        s.check("материалы другой конструкции не попадают в список", all(x["construction_id"] == new_id for x in choices["materials"]))
        card = get(f"work-places/albums/{aid}")
        plan = [row for row in card["materials"] if row["construction_id"] == new_id]
        s.eq("в карточке три редактируемые плановые позиции", sorted(row["planned_quantity"] for row in plan),
             [7.25, 10, 25])
        detail_plan = next(row for row in plan if row["planned_quantity"] == 25)
        eng.put(base + "/materials", json={"item_id": detail_plan["id"], "material_id": detail_plan["material_id"],
                "construction_id": new_id, "planned_quantity": 30}).raise_for_status()
        s.eq("редактирование в дереве обновляет свод", get("rebar/positions", album_id=aid, search=mark)["totals"]["planned"], 40)
        for row in plan:
            eng.delete(base + f"/materials/{row['material_id']}", params={"construction_id": new_id}).raise_for_status()
        eng.delete(base + f"/constructions/{new_id}").raise_for_status()
        s.eq("удаление из альбома обновляет оба свода",
             [len(get("concrete", album_id=aid, search=mark)["items"]), get("rebar/positions", album_id=aid, search=mark)["total"]], [0, 0])


if __name__ == "__main__":
    sys.exit(run(Suite("s31", "Ведомость и факты в сводах"), body))
