"""Набор 26 — «Древо объекта»: единое дерево (зоны → секции → альбомы-листики)
и ведомость объёмов работ альбома РД (план/факт, CRUD, RBAC, аудит)."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, uid  # noqa: E402


def _find_section_with_album(node):
    if node.get("type") == "section":
        for c in node.get("children", []):
            if c.get("type") == "album":
                return node, c
    for c in node.get("children", []):
        got = _find_section_with_album(c)
        if got:
            return got
    return None


def body(s: Suite) -> None:
    eng = s.client("engineer")
    adm = s.client("admin")
    pro = s.client("prorab")
    mgr = s.client("manager")

    s.section("древо объекта: состав и структура")
    r = eng.get("/api/object-tree")
    s.status("GET /api/object-tree (инженер)", r, 200)
    d = r.json()
    s.check("в ответе есть объект", bool(d.get("site")), str(d.get("site")))
    cnt = d.get("counts", {})
    s.check("счётчики зон/секций/альбомов присутствуют",
            all(k in cnt for k in ("zones", "sections", "albums")), str(cnt))
    s.eq("секций в дереве", cnt.get("sections"), 7)
    s.eq("альбомов в дереве", cnt.get("albums"), 18)
    s.eq("зон в дереве", cnt.get("zones"), 7)
    s.eq("инженер может редактировать (can_edit)", d.get("can_edit"), True)

    tree = d.get("tree", [])
    s.eq("корень дерева один", len(tree), 1)
    root = tree[0]
    s.eq("корень — узел типа zone", root.get("type"), "zone")
    s.check("у корня есть ветки (блоки)", len(root.get("children", [])) >= 3,
            str(len(root.get("children", []))))

    found = None
    for rt in tree:
        found = _find_section_with_album(rt)
        if found:
            break
    s.check("в дереве есть секция с альбомом-листиком", found is not None)
    if found:
        sec, alb = found
        s.eq("секция — узел типа section", sec.get("type"), "section")
        s.eq("альбом — узел типа album", alb.get("type"), "album")
        s.eq("альбом-листик не имеет детей", len(alb.get("children", [])), 0)
        s.check("у листика есть сводка бетона", "concrete_volume" in alb, str(list(alb.keys())))
        s.check("у листика есть число позиций ВОР", "boq_lines" in alb, str(list(alb.keys())))

    r = pro.get("/api/object-tree")
    s.status("GET /api/object-tree (прораб)", r, 200)
    s.eq("прораб не может редактировать (can_edit)", r.json().get("can_edit"), False)

    s.section("ведомость объёмов работ альбома (ВОР): детали и CRUD")
    wt = eng.get("/api/refs/work-types", params={"active": "true", "limit": 50}).json()["items"]
    s.check("справочник видов работ не пуст", len(wt) >= 2, str(len(wt)))
    wt1, wt2 = wt[0], wt[1]

    code = "ТСТ-" + uid("a")[2:7].upper()
    r = eng.post("/api/work-places/albums",
                 json={"code": code, "name": "Тестовый альбом ВОР", "kind": "КЖ"})
    if not s.status("создание тестового альбома", r, 201):
        for c in (eng, adm, pro, mgr):
            c.close()
        return
    aid = r.json()["id"]

    r = eng.get(f"/api/work-places/albums/{aid}")
    s.status("детали альбома (краткая информация + ВОР)", r, 200)
    det = r.json()
    s.eq("у нового альбома ВОР пуста", len(det["boq"]), 0)
    s.check("в деталях есть сводка бетон/арматура",
            "concrete_volume" in det and "rebar_positions" in det, str(list(det.keys())))
    s.eq("чтение альбома доступно (can_edit)", det.get("can_edit"), True)

    r = eng.post(f"/api/work-places/albums/{aid}/boq",
                 json={"work_type_id": wt1["id"], "planned_volume": 100, "note": "позиция 1"})
    s.status("добавление позиции ВОР", r, 201)
    item = r.json()
    s.eq("вид работы записан", item["work_type_id"], wt1["id"])
    s.eq("единица унаследована от вида работы", item["unit"], wt1.get("unit"))
    s.eq("плановый объём сохранён", item["planned_volume"], 100.0)
    iid = item["id"]

    r = eng.post(f"/api/work-places/albums/{aid}/boq",
                 json={"work_type_id": wt1["id"], "planned_volume": 5})
    s.status("дубль вида работы в ВОР → 409", r, 409)

    r = eng.post(f"/api/work-places/albums/{aid}/boq",
                 json={"work_type_id": wt2["id"], "planned_volume": 50})
    s.status("вторая позиция ВОР", r, 201)
    iid2 = r.json()["id"]

    r = eng.patch(f"/api/work-places/album-work-items/{iid}",
                  json={"work_type_id": wt1["id"], "planned_volume": 123.5,
                        "note": "правка", "sort_order": 2, "is_active": True})
    s.status("правка позиции ВОР", r, 200)
    s.eq("плановый объём обновлён", r.json()["planned_volume"], 123.5)

    r = eng.get(f"/api/work-places/albums/{aid}")
    boq = r.json()["boq"]
    s.eq("в ВОР две позиции", len(boq), 2)
    s.check("факт — число (агрегат из фактов работ)",
            all(isinstance(b["fact_volume"], (int, float)) for b in boq), str(boq)[:200])
    with_plan = [b for b in boq if b["planned_volume"]]
    s.check("процент считается, когда план > 0",
            all(b["percent"] is not None for b in with_plan), str(with_plan)[:200])

    r = pro.post(f"/api/work-places/albums/{aid}/boq",
                 json={"work_type_id": wt2["id"], "planned_volume": 1})
    s.status("прорабу закрыта правка ВОР → 403", r, 403)
    r = mgr.post(f"/api/work-places/albums/{aid}/boq",
                 json={"work_type_id": wt1["id"], "planned_volume": 1})
    s.status("руководителю закрыта правка ВОР → 403", r, 403)
    r = pro.get(f"/api/work-places/albums/{aid}")
    s.status("прораб читает альбом с ВОР → 200", r, 200)

    r = eng.delete(f"/api/work-places/album-work-items/{iid2}")
    s.status("удаление позиции ВОР (инженер)", r, 200)
    r = eng.get(f"/api/work-places/albums/{aid}")
    s.eq("после удаления осталась одна позиция", len(r.json()["boq"]), 1)

    r = adm.delete(f"/api/work-places/album-work-items/{iid}")
    s.status("удаление позиции ВОР (админ)", r, 200)

    r = adm.get("/api/audit", params={"action": "album_boq_create"})
    s.status("журнал аудита доступен", r, 200)
    s.check("в аудите есть album_boq_create", r.json()["total"] >= 1, str(r.json()["total"]))

    # позиция ВОР добавляется снова, чтобы проверить каскад удаления альбома
    r = eng.post(f"/api/work-places/albums/{aid}/boq",
                 json={"work_type_id": wt1["id"], "planned_volume": 10})
    s.status("повторное добавление позиции (для каскада)", r, 201)
    r = eng.delete(f"/api/work-places/albums/{aid}")
    s.status("удаление test-альбома с позициями ВОР (каскад)", r, 200)

    for c in (eng, adm, pro, mgr):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s26_object_tree", "Древо объекта и ведомость объёмов работ"), body))
