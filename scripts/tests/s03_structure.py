"""Набор 03 — структура объекта: объект, проекты, договоры, секции, зоны, альбомы РД."""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, uid  # noqa: E402

# шифры альбомов из рабочей документации объекта (README, раздел «Место выполнения работ»)
FORMER_CODES = {"КЖ-29": "КЖ-15.1", "КЖ-30": "КЖ-15.2", "КЖ-31": "КЖ-15.4",
                "КЖ-32": "КЖ-15.7", "КЖ-33": "КЖ-15.10", "КЖ-34": "КЖ-15.13",
                "КМ-40": "КМ-21.2"}


def body(s: Suite) -> None:
    eng = s.client("engineer")
    pro = s.client("prorab")
    mgr = s.client("manager")

    s.section("объект строительства")
    r = eng.get("/api/sites")
    s.status("список объектов", r, 200)
    sites = r.json()["items"]
    s.eq("объект один — аэровокзальный комплекс", len(sites), 1)
    site = sites[0]
    s.check("название объекта — аэропорт Горно-Алтайск",
            "Горно-Алтайск" in site["name"], site["name"])
    s.eq("проектов на объекте", site["projects"], 4)
    s.eq("договоров", site["contracts"], 3)
    s.eq("секций и подобъектов", site["sections"], 7)
    s.eq("зон в дереве", site["zones"], 7)
    r = eng.get(f"/api/sites/{site['id']}")
    s.status("карточка объекта", r, 200)
    d = r.json()
    s.check("в карточке есть проекты, договоры, секции и дерево зон",
            all(k in d for k in ("projects", "contracts", "sections", "zones")), str(list(d.keys())))
    s.eq("проектов в карточке", len(d["projects"]), 4)
    r = eng.get("/api/sites/9999")
    s.status("несуществующий объект", r, 404)

    s.section("проекты и договоры (без финансового учёта)")
    r = eng.get("/api/projects")
    s.status("список проектов", r, 200)
    names = [p["name"] for p in r.json()["items"]]
    s.check("проекты покрывают секции 1–4, сети и благоустройство", len(names) == 4, str(names))
    r = eng.get("/api/contracts")
    s.status("список договоров", r, 200)
    contracts = r.json()["items"]
    s.eq("договоров 3 (генподряд + 2 субподряда)", len(contracts), 3)
    c0 = contracts[0]
    s.check("договор: только справочные поля (номер, предмет, сроки)",
            all(k in c0 for k in ("number", "subject", "signed_at", "valid_until")), str(list(c0.keys())))
    s.check("в договоре нет денежных полей (финансовый учёт исключён)",
            not any(k in c0 for k in ("amount", "sum", "price", "budget")), str(list(c0.keys())))

    s.section("секции и подобъекты")
    r = eng.get("/api/sections")
    s.status("список секций", r, 200)
    secs = r.json()["items"]
    s.eq("всего секций и подобъектов", len(secs), 7)
    main = [x for x in secs if not x["is_subobject"]]
    sub = [x for x in secs if x["is_subobject"]]
    s.eq("основных секций 4", len(main), 4)
    s.eq("подобъектов 3", len(sub), 3)
    s.eq("секции называются «Секция 1…4»", [x["name"] for x in main],
         ["Секция 1", "Секция 2", "Секция 3", "Секция 4"])
    r = eng.get("/api/sections", params={"include_subobjects": False})
    s.eq("без подобъектов — 4 записи", len(r.json()["items"]), 4)
    r = pro.get("/api/sections")
    s.status("прораб видит секции (только чтение)", r, 200)

    s.section("дерево зон")
    r = eng.get("/api/zones")
    s.status("дерево зон", r, 200)
    tree = r.json()["tree"]
    s.eq("корень дерева один", len(tree), 1)
    root = tree[0]
    s.eq("корень — аэровокзальный комплекс", root["kind"], "объект")
    s.check("у корня есть дочерние блоки", len(root.get("children", [])) >= 3,
            str([c["name"] for c in root.get("children", [])]))
    kinds = {z["kind"] for z in root.get("children", [])}
    s.check("блоки — уровень «блок»", kinds == {"блок"}, str(kinds))
    levels3 = [c["kind"] for b in root.get("children", []) for c in b.get("children", [])]
    s.check("третий уровень — «участок»", set(levels3) == {"участок"}, str(set(levels3)))
    r = eng.get("/api/zones", params={"flat": True})
    s.eq("плоский список зон", r.json()["count"], 7)
    r = eng.get("/api/zones", params={"with_stats": True})
    node = r.json()["tree"][0]
    s.check("в дереве со статистикой есть счётчики фактов/объёмов",
            "facts" in node and "volume" in node, str(list(node.keys())))

    s.section("зоны: создание, вложенность, защита от удаления")
    name_a = "Тестовый блок " + uid("z")
    r = eng.post("/api/zones", json={"name": name_a, "kind": "блок", "code": "ТСТ-Б"})
    if s.status("создание зоны", r, 201):
        za = r.json()["id"]
        r = eng.post("/api/zones", json={"name": "Тестовый участок " + uid("z"),
                                         "parent_id": za, "kind": "участок"})
        s.status("создание дочерней зоны", r, 201)
        zb = r.json()["id"] if r.status_code == 201 else None
        r = eng.delete(f"/api/zones/{za}")
        s.status("удаление зоны с потомком", r, 409)
        r = eng.patch(f"/api/zones/{za}", json={"name": name_a + " (правка)", "kind": "блок"})
        s.status("правка зоны", r, 200)
        s.eq("имя зоны изменилось", r.json()["name"], name_a + " (правка)")
        if zb:
            r = eng.delete(f"/api/zones/{zb}")
            s.status("удаление свободной дочерней зоны", r, 200)
        r = eng.delete(f"/api/zones/{za}")
        s.status("удаление освободившейся зоны", r, 200)
    r = eng.delete("/api/zones/4")
    s.status("удаление зоны с потомками (ветка «Наружные сети»)", r, 409)
    r = eng.post("/api/zones", json={"name": ""})
    s.status("создание зоны без имени", r, (400, 422))
    r = mgr.post("/api/zones", json={"name": "нельзя"})
    s.status("руководителю закрыто редактирование зон", r, 403)

    s.section("места выполнения работ: секции + альбомы РД")
    r = eng.get("/api/work-places")
    s.status("страница «место выполнения работ»", r, 200)
    wp = r.json()
    s.check("секций не меньше 4", len(wp["sections"]) >= 4, str(len(wp["sections"])))
    s.eq("альбомов РД 18", len(wp["albums"]), 18)
    s.check("инженеру доступно редактирование", wp["can_edit"] is True)
    a0 = wp["albums"][0]
    s.check("у альбома есть статистика: объём бетона и позиции армирования",
            "concrete_volume" in a0 and "rebar_positions" in a0, str(list(a0.keys())))
    s.check("статистика альбома не нулевая",
            a0["concrete_volume"] > 0 and a0["rebar_positions"] > 0, str(a0)[:200])
    s.check("у альбома есть наименование РД", bool(a0["name"]) and a0["name"] != "", a0["name"])
    r = pro.get("/api/work-places")
    s.check("прораб видит места работ без права правки",
            r.status_code == 200 and r.json()["can_edit"] is False, str(r.status_code))
    sec0 = wp["sections"][0]
    s.check("у секции есть счётчики альбомов и бетона",
            "albums" in sec0 and "concrete_volume" in sec0, str(list(sec0.keys())))

    s.section("альбомы РД: текущий и прежний шифр")
    r = eng.get("/api/work-places/albums")
    s.status("реестр альбомов", r, 200)
    albums = r.json()["items"]
    s.eq("активных альбомов 18", len(albums), 18)
    by_code = {a["code"]: a for a in albums}
    with_former = {a["code"]: a["former_codes"] for a in albums if a.get("former_codes")}
    s.eq("альбомов с прежним шифром", len(with_former), len(FORMER_CODES))
    for former, current in FORMER_CODES.items():
        s.check(f"прежний шифр {former} → альбом {current}",
                current in with_former and former in with_former[current],
                str(with_former.get(current)))
    s.check("все текущие шифры нормализованы (КЖ-15.1, КМ-21.1)",
            all(("-" in c and c == c.upper()) for c in by_code), str(sorted(by_code))[:300])
    r = eng.get("/api/work-places/albums", params={"search": "КЖ-29"})
    s.check("поиск альбома по ПРЕЖНЕМУ шифру",
            r.status_code == 200 and [x["code"] for x in r.json()["items"]] == ["КЖ-15.1"],
            str([x["code"] for x in r.json().get("items", [])]))
    r = eng.get("/api/work-places/albums", params={"search": "кж 15.10"})
    s.check("поиск по текущему шифру без учёта регистра и разделителя",
            any(x["code"] == "КЖ-15.10" for x in r.json()["items"]),
            str([x["code"] for x in r.json().get("items", [])]))
    r = eng.get("/api/work-places/albums", params={"search": "Фундаментная"})
    s.check("поиск альбома по наименованию", any("Фундамент" in (x["name"] or "")
                                                for x in r.json()["items"]))
    r = eng.get("/api/work-places/albums", params={"section_id": 1})
    s.check("фильтр альбомов по секции",
            r.status_code == 200 and all(x["section_id"] == 1 for x in r.json()["items"])
            and len(r.json()["items"]) >= 1, str(len(r.json().get("items", []))))
    r = eng.get("/api/work-places/albums", params={"active": False})
    s.eq("неактивных альбомов нет", r.json()["count"], 0)

    s.section("альбомы: нормализация шифра при создании")
    import uuid

    created: list[int] = []
    num = uuid.uuid4().int % 900 + 100
    raw_code = f"тст {num},5"                      # нижний регистр, пробел, запятая
    expected = f"ТСТ-{num}.5"
    r = eng.post("/api/work-places/albums",
                 json={"code": raw_code, "name": "Тестовый альбом (набор 03)",
                       "former_codes": ["тст 999.1", expected, ""], "section_id": 1})
    if s.status("создание альбома", r, 201):
        a = r.json()
        created.append(a["id"])
        s.eq("шифр нормализован (регистр, дефис, запятая → точка)", a["code"], expected)
        s.eq("прежний шифр тоже нормализован", a["former_codes"], [f"ТСТ-999.1"])
        s.eq("вид альбома определён по шифру", a["kind"], "ТСТ")
        s.eq("секция привязана", a["section_id"], 1)
        r = eng.post("/api/work-places/albums",
                     json={"code": expected.replace("-", " ").lower(), "name": "Дубль"})
        s.status("дубль шифра в другой записи", r, 409)
        if r.status_code == 201:
            created.append(r.json()["id"])
        r = eng.post("/api/work-places/albums", json={"code": "КЖ-29", "name": "Занятый прежний"})
        s.status("шифр, числящийся прежним у другого альбома", r, 409)
        if r.status_code == 201:
            created.append(r.json()["id"])
        r = eng.patch(f"/api/work-places/albums/{a['id']}",
                      json={"code": expected, "name": "Тестовый альбом (правка)",
                            "former_codes": ["ТСТ 999.2"], "section_id": 2, "kind": "КЖ",
                            "sort_order": 99})
        s.status("правка альбома", r, 200)
        if r.status_code == 200:
            s.eq("наименование обновлено", r.json()["name"], "Тестовый альбом (правка)")
            s.eq("секция перепривязана", r.json()["section_id"], 2)
            s.eq("прежний шифр заменён", r.json()["former_codes"], ["ТСТ-999.2"])
            s.eq("шифр не «съехал» при правке", r.json()["code"], expected)
        r = eng.get("/api/work-places/albums", params={"search": expected})
        s.check("созданный альбом находится поиском",
                any(x["id"] == a["id"] for x in r.json()["items"]), r.text[:200])
        r = eng.delete(f"/api/work-places/albums/{a['id']}")
        s.status("удаление пустого альбома", r, 200)
    r = eng.post("/api/work-places/albums", json={"code": "   ", "name": "Без шифра"})
    s.status("альбом без шифра", r, (400, 422))
    for aid in created:                            # уборка на случай ошибок
        eng.delete(f"/api/work-places/albums/{aid}")
    r = eng.get("/api/work-places/albums")
    s.eq("после уборки снова 18 альбомов", r.json()["count"], 18)

    s.section("альбом/секция используются → деактивация вместо удаления")
    album_id = by_code["КЖ-15.1"]["id"]
    r = eng.delete(f"/api/work-places/albums/{album_id}")
    s.status("удаление занятого альбома", r, 409)
    r = eng.get("/api/work-places/albums", params={"search": "КЖ-15.1"})
    s.check("деактивированный альбом не виден в реестре активных",
            all(x["id"] != album_id for x in r.json()["items"]), str(r.json()["count"]))
    all_albums = eng.get("/api/work-places").json()["albums"]
    rec = next((x for x in all_albums if x["id"] == album_id), {})
    s.check("занятый альбом деактивирован, а не удалён", rec.get("is_active") is False,
            str(rec)[:200])
    r = eng.get("/api/work-places")
    s.eq("в общем списке альбомов по-прежнему 18", len(r.json()["albums"]), 18)
    r = eng.patch(f"/api/work-places/albums/{album_id}",
                  json={"code": "КЖ-15.1", "name": rec.get("name") or "Фундаментная плита секции 1",
                        "former_codes": ["КЖ-29"],
                        "section_id": rec.get("section_id"), "kind": "КЖ",
                        "sort_order": rec.get("sort_order") or 0, "is_active": True})
    s.status("альбом возвращён в работу", r, 200)
    s.eq("альбом снова активен", r.json()["is_active"], True)

    sec1 = next(x for x in wp["sections"] if x["name"] == "Секция 1")
    r = eng.delete(f"/api/work-places/sections/{sec1['id']}")
    s.status("удаление занятой секции", r, 409)
    r = eng.patch(f"/api/work-places/sections/{sec1['id']}",
                  json={"name": "Секция 1", "code": "1", "is_subobject": False,
                        "sort_order": 1, "is_active": True})
    s.status("секция 1 восстановлена", r, 200)
    s.eq("секция 1 активна", r.json()["is_active"], True)

    s.section("секции: создание и уборка")
    sec_name = "Тестовая секция " + uid("s")
    r = eng.post("/api/work-places/sections", json={"name": sec_name, "code": "ТС",
                                                    "is_subobject": True, "sort_order": 90})
    if s.status("создание подобъекта", r, 201):
        sid = r.json()["id"]
        s.eq("признак подобъекта", r.json()["is_subobject"], True)
        r = eng.post("/api/work-places/sections", json={"name": sec_name})
        s.status("дубль имени секции", r, 409)
        r = eng.patch(f"/api/work-places/sections/{sid}",
                      json={"name": sec_name, "code": "ТС2", "is_subobject": False,
                            "sort_order": 91, "is_active": True})
        s.status("правка секции", r, 200)
        s.eq("код секции изменён", r.json()["code"], "ТС2")
        r = eng.get("/api/sections")
        s.eq("новая секция видна в общем списке", len(r.json()["items"]), 8)
        r = eng.delete(f"/api/work-places/sections/{sid}")
        s.status("удаление свободной секции", r, 200)
        r = eng.get("/api/sections")
        s.eq("после уборки снова 7 секций", len(r.json()["items"]), 7)

    s.section("паспорт площадки: редактирование (только админ)")
    adm = s.client("admin")
    orig = eng.get("/api/sites").json()["items"][0]
    r = adm.patch(f"/api/sites/{orig['id']}", json={
        "customer": "Тестовый заказчик", "general_contractor": "Тестовый генподрядчик",
        "address": "Тестовый адрес, 1", "start_date": "2026-01-15", "end_date": "2027-06-30",
        "description": "Тестовое описание паспорта"})
    s.status("админ обновляет паспорт", r, 200)
    d = r.json()
    s.eq("заказчик обновлён", d["customer"], "Тестовый заказчик")
    s.eq("генподрядчик обновлён", d["general_contractor"], "Тестовый генподрядчик")
    s.eq("адрес обновлён", d["address"], "Тестовый адрес, 1")
    s.eq("дата начала обновлена", d["start_date"], "2026-01-15")
    s.eq("дата окончания обновлена", d["end_date"], "2027-06-30")
    s.eq("описание обновлено", d["description"], "Тестовое описание паспорта")
    s.eq("счётчики проектов сохранены", d["projects"], orig["projects"])
    r = eng.patch(f"/api/sites/{orig['id']}", json={"customer": "Инженер"})
    s.status("инженеру отказано", r, 403)
    r = pro.patch(f"/api/sites/{orig['id']}", json={"customer": "Прораб"})
    s.status("прорабу отказано", r, 403)
    r = mgr.patch(f"/api/sites/{orig['id']}", json={"customer": "Менеджер"})
    s.status("менеджеру отказано", r, 403)
    r = adm.patch(f"/api/sites/{orig['id']}", json={})
    s.status("пустой патч → 422", r, 422)
    r = adm.patch(f"/api/sites/{orig['id']}", json={"name": "   "})
    s.status("пустое название → 422", r, 422)
    r = adm.patch(f"/api/sites/{orig['id']}", json={"start_date": "15.01.2026"})
    s.status("неверный формат даты → 422", r, 422)
    r = adm.patch("/api/sites/9999", json={"customer": "X"})
    s.status("несуществующий объект → 404", r, 404)
    r = adm.get("/api/audit", params={"action": "site_update"})
    s.status("журнал аудита доступен", r, 200)
    aud = r.json()["items"]
    s.check("в аудите есть site_update", any(i["action"] == "site_update" for i in aud))
    det = (aud[0].get("detail") if aud else None) or {}
    s.check("аудит хранит до/после", "before" in det and "after" in det, str(det)[:200])
    r = adm.patch(f"/api/sites/{orig['id']}", json={
        "customer": orig["customer"], "general_contractor": orig["general_contractor"],
        "address": orig["address"], "start_date": orig["start_date"],
        "end_date": orig["end_date"], "description": orig["description"]})
    s.status("паспорт восстановлен", r, 200)
    s.eq("заказчик восстановлен", r.json()["customer"], orig["customer"])
    adm.close()

    for c in (eng, pro, mgr):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s03_structure", "Структура объекта и альбомы РД"), body))
