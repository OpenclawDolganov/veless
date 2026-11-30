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
                any(row["Элемент"] == key and row["План, кг"] == 2250 for row in registry))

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


if __name__ == "__main__":
    sys.exit(run(Suite("s31", "Ведомость и факты в сводах"), body))
