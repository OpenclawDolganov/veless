"""Набор 08 — свод армирования: 2018 позиций / 18 альбомов РД, план-факт (изготовлено —
смонтировано = остаток), материалы «Арматура А500/А240 Ø8–28», фасетки, экспорт, пересчёт."""
from __future__ import annotations

import io
import pathlib
import re
import sys
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, today, uid  # noqa: E402

D = today() - timedelta(days=22)          # вне окна демо-данных
POSITIONS = 2018
ALBUMS = 18
MATERIALS = 20
PLANNED_TOTAL = 6428809.3
SHOP_RECORDS = 503
SHOP_WEIGHT = 339542.6
CODE_RE = re.compile(r"^[А-ЯЁ]{1,4}-\d+(\.\d+)?$")


def _texts(ws) -> list[str]:
    out = []
    for row in ws.iter_rows(values_only=True):
        for c in row:
            if c is not None:
                out.append(str(c))
    return out


def body(s: Suite) -> None:
    eng = s.client("engineer")
    adm = s.client("admin")
    pro = s.client("prorab")
    mgr = s.client("manager")

    # ------------------------------------------------------------------ #
    s.section("KPI свода армирования")
    r = eng.get("/api/rebar/kpi")
    if not s.status("GET /api/rebar/kpi 200", r, 200):
        return
    k = r.json()
    s.eq("позиций в своде", k["positions"], POSITIONS)
    s.eq("альбомов РД", k["albums"], ALBUMS)
    s.eq("материалов арматуры", k["materials"], MATERIALS)
    s.near("план по проекту, кг", k["planned"], PLANNED_TOTAL, 1)
    s.eq("записей журнала цеха", k["shop_records"], SHOP_RECORDS)
    s.near("изготовлено по журналу цеха, кг", k["shop_weight"], SHOP_WEIGHT, 0.5)
    s.near("изготовлено = журналу цеха", k["manufactured"], SHOP_WEIGHT, 0.5)
    s.near("остаток = проект − смонтировано", k["remaining"],
           k["planned"] - k["installed"], 0.1)
    s.near("готовность = смонтировано/план", k["readiness"],
           k["installed"] / k["planned"] * 100, 0.05)
    s.near("готовность изготовления = изготовлено/план", k["manufacture_readiness"],
           k["manufactured"] / k["planned"] * 100, 0.05)
    s.check("смонтировано ≥ 0",
            0 <= k["installed"], str(k["installed"]))
    s.check("остаток монтажа ≥ 0", k["remaining"] >= -0.5, str(k["remaining"]))
    for label, cl in (("прораб", pro), ("менеджер", mgr), ("админ", adm)):
        s.eq(f"kpi доступен ({label})", cl.get("/api/rebar/kpi").status_code, 200)
    s.eq("kpi без токена — 401", s.client().get("/api/rebar/kpi").status_code, 401)

    # ------------------------------------------------------------------ #
    s.section("свод по альбомам РД")
    ra = eng.get("/api/rebar/albums")
    s.status("GET /api/rebar/albums 200", ra, 200)
    al = ra.json()
    s.eq("альбомов в своде", len(al["items"]), ALBUMS)
    a0 = al["items"][0]
    for f in ("album_code", "album_id", "name", "former_codes", "section", "positions", "pieces",
              "planned", "manufactured", "installed", "remaining", "readiness"):
        s.check(f"поле альбома «{f}»", f in a0, str(list(a0.keys())))
    s.eq("позиций по альбомам = 2018", al["totals"]["positions"], POSITIONS)
    s.near("план по альбомам = KPI", al["totals"]["planned"], k["planned"], 1)
    s.check("шифры альбомов нормализованы",
            all(CODE_RE.match(x["album_code"] or "") for x in al["items"]),
            str([x["album_code"] for x in al["items"] if not CODE_RE.match(x["album_code"] or "")]))
    s.check("остаток = проект − смонтировано (по альбомам)",
            all(abs(float(x["remaining"]) - (float(x["planned"]) - float(x["installed"])))
                < 0.15 for x in al["items"]))
    s.check("готовность = смонтировано/план (по альбомам)",
            all(abs(float(x["readiness"])
                    - (float(x["installed"]) / float(x["planned"]) * 100
                       if float(x["planned"]) else 0)) < 0.15 for x in al["items"]))
    s.check("у каждого альбома есть позиции и план",
            all(int(x["positions"]) > 0 and float(x["planned"]) > 0 for x in al["items"]))
    s.check("альбомы привязаны к базе (album_id)",
            all(x["album_id"] for x in al["items"]),
            str([x["album_code"] for x in al["items"] if not x["album_id"]]))
    s.check("есть альбомы с прежними шифрами",
            sum(1 for x in al["items"] if x["former_codes"]) >= 5,
            str([x["album_code"] for x in al["items"] if x["former_codes"]]))
    s.check("свод отсортирован по шифру",
            [x["album_code"] for x in al["items"]]
            == sorted(x["album_code"] for x in al["items"]))
    diff = float(k["manufactured"]) - float(al["totals"]["manufactured"])
    s.check("расхождение «журнал цеха − позиции» = непривязанные записи",
            0 <= diff < SHOP_WEIGHT, f"{diff:.1f} кг")

    # позиции одного альбома сходятся со сводом
    alb = al["items"][0]
    rp = eng.get("/api/rebar/positions", params={"album_code": alb["album_code"],
                                                 "limit": 3000}).json()
    s.eq("позиций альбома в реестре = своду", rp["total"], int(alb["positions"]))
    s.near("план альбома в реестре = своду", rp["totals"]["planned"], float(alb["planned"]), 0.5)
    s.near("изготовлено альбома в реестре = своду", rp["totals"]["manufactured"],
           float(alb["manufactured"]), 0.5)

    # ------------------------------------------------------------------ #
    s.section("реестр позиций: пагинация и фильтры")
    r0 = eng.get("/api/rebar/positions")
    s.status("GET /api/rebar/positions 200", r0, 200)
    p0 = r0.json()
    s.eq("всего позиций", p0["total"], POSITIONS)
    s.eq("лимит по умолчанию 100", p0["limit"], 100)
    s.eq("страница = 100 записей", len(p0["items"]), 100)
    s.near("план по всем позициям = KPI", p0["totals"]["planned"], k["planned"], 1)
    s.near("изготовлено по позициям ≤ журналу цеха", p0["totals"]["manufactured"],
           k["manufactured"], diff + 1)
    s.near("остаток по позициям = проект − смонтировано", p0["totals"]["remaining"],
           p0["totals"]["planned"] - p0["totals"]["installed"], 0.5)
    b0 = p0["items"][0]
    for f in ("id", "album_code", "album_id", "album_name", "section", "section_id", "construct",
              "element", "position_no", "diameter", "grade", "length", "total_count",
              "weight_per_meter", "planned_weight", "manufactured_weight", "installed_weight",
              "remaining_weight", "material_type", "readiness"):
        s.check(f"поле позиции «{f}»", f in b0, str(list(b0.keys())))
    s.check("вес 1 м > 0", all(float(x["weight_per_meter"]) > 0 for x in p0["items"]))
    s.check("план = длина × количество × вес 1 м",
            all(abs(float(x["planned_weight"])
                    - float(x["length"]) * float(x["total_count"]) * float(x["weight_per_meter"]))
                < max(1.0, float(x["planned_weight"]) * 0.01) for x in p0["items"]),
            str([(x["planned_weight"], x["length"], x["total_count"], x["weight_per_meter"])
                 for x in p0["items"]][:2]))
    s.check("готовность позиции = смонтировано/план",
            all(abs(float(x["readiness"])
                    - (float(x["installed_weight"]) / float(x["planned_weight"]) * 100
                       if float(x["planned_weight"]) else 0)) < 0.15 for x in p0["items"]))

    pg = eng.get("/api/rebar/positions", params={"limit": 3, "offset": 3}).json()
    s.eq("offset сдвигает страницу", [x["id"] for x in pg["items"]],
         [x["id"] for x in p0["items"][3:6]])
    s.eq("total не зависит от страницы", pg["total"], POSITIONS)

    rc = eng.get("/api/rebar/positions", params={"album_code": "кж 15,1", "limit": 3000}).json()
    s.check("шифр «кж 15,1» нормализован к «КЖ-15.1»", rc["total"] >= 1
            and all(x["album_code"] == "КЖ-15.1" for x in rc["items"]),
            f"total={rc['total']}")
    rc2 = eng.get("/api/rebar/positions", params={"album_code": "КЖ-15.1", "limit": 3000}).json()
    s.eq("нормализация не меняет выборку", rc["total"], rc2["total"])
    ri = eng.get("/api/rebar/positions", params={"album_id": rc["items"][0]["album_id"],
                                                 "limit": 3000}).json()
    s.eq("фильтр album_id = фильтру album_code", ri["total"], rc["total"])
    rd = eng.get("/api/rebar/positions", params={"diameter": 16, "limit": 3000}).json()
    s.check("фильтр по диаметру Ø16", rd["total"] >= 1
            and all(float(x["diameter"]) == 16 for x in rd["items"]), str(rd["total"]))
    rg = eng.get("/api/rebar/positions", params={"grade": "а500", "limit": 3000}).json()
    s.check("фильтр по классу (регистр не важен)", rg["total"] >= 1
            and all(str(x["grade"]).upper() == "А500" for x in rg["items"]), str(rg["total"]))
    s.check("классы А500 и А240 делят свод", rg["total"] < POSITIONS, str(rg["total"]))
    rs = eng.get("/api/rebar/positions",
                 params={"section_id": eng.get("/api/rebar/facets").json()["sections"][0]["id"],
                         "limit": 3000}).json()
    s.check("фильтр по секции", rs["total"] >= 1
            and len({x["section_id"] for x in rs["items"]}) == 1, str(rs["total"]))
    rq = eng.get("/api/rebar/positions", params={"search": b0["position_no"], "limit": 3000}).json()
    s.check("поиск по номеру позиции", rq["total"] >= 1
            and any(x["id"] == b0["id"] for x in rq["items"]), str(rq["total"]))
    rq2 = eng.get("/api/rebar/positions", params={"search": (b0["construct"] or "")[:12],
                                                  "limit": 3000}).json()
    s.check("поиск по конструктиву", rq2["total"] >= 1, str(rq2["total"]))
    rm = eng.get("/api/rebar/positions", params={"only_moving": True, "limit": 3000}).json()
    s.check("only_moving — только с движением", rm["total"] >= 1
            and all(float(x["manufactured_weight"]) or float(x["installed_weight"])
                    for x in rm["items"]), str(rm["total"]))
    s.check("only_moving ⊆ всего свода", rm["total"] < POSITIONS, str(rm["total"]))
    s.near("изготовлено в only_moving = изготовлено по своду", rm["totals"]["manufactured"],
           p0["totals"]["manufactured"], 0.5)
    rz = eng.get("/api/rebar/positions", params={"album_code": "КЖ-15.1", "diameter": 16,
                                                 "grade": "А500", "limit": 3000}).json()
    s.check("комбинация фильтров", rz["total"] >= 0
            and all(x["album_code"] == "КЖ-15.1" and float(x["diameter"]) == 16
                    and str(x["grade"]).upper() == "А500" for x in rz["items"]), str(rz["total"]))
    s.check("фильтр «ничего не найдено» → пустой список",
            eng.get("/api/rebar/positions",
                    params={"album_code": "КЖ-99.99", "limit": 10}).json()["total"] == 0)

    # ------------------------------------------------------------------ #
    s.section("карточка позиции")
    # Movement includes installations, including facts retained after deleting a report.
    mv = next(row for row in rm["items"] if row["manufactured_weight"] > 0)
    rd1 = eng.get(f"/api/rebar/positions/{mv['id']}")
    s.status("GET /api/rebar/positions/{id} 200", rd1, 200)
    d1 = rd1.json()
    for f in ("count_per_unit", "source", "album", "shop_history", "install_history", "totals"):
        s.check(f"поле карточки «{f}»", f in d1, str(list(d1.keys())))
    s.eq("альбом в карточке", d1["album"]["code"], mv["album_code"])
    s.check("у альбома есть прежние шифры (поле)", isinstance(d1["album"]["former_codes"], list))
    s.check("есть история изготовления", len(d1["shop_history"]) >= 1, str(len(d1["shop_history"])))
    s.near("итоги карточки: изготовлено", d1["totals"]["shop_weight"],
           sum(float(x["weight"]) for x in d1["shop_history"]), 0.15)
    s.near("итоги карточки: смонтировано", d1["totals"]["install_weight"],
           sum(float(x["weight"]) for x in d1["install_history"]), 0.15)
    s.near("изготовлено в карточке = позиции", d1["totals"]["shop_weight"],
           float(mv["manufactured_weight"]), 0.15)
    s.check("записи истории с датой/количеством/весом/бригадой",
            all({"id", "date", "count", "weight", "source"} <= set(x) for x in d1["shop_history"]))
    s.eq("кол-во на единицу > 0 (из проекта)", bool(float(d1["count_per_unit"] or 0) > 0), True)
    s.check("история монтажа содержит вид работ и прораба",
            all("work_type" in x and "foreman" in x for x in d1["install_history"])
            if d1["install_history"] else True)
    s.eq("несуществующая позиция — 404",
         eng.get("/api/rebar/positions/99999999").status_code, 404)
    s.eq("карточка доступна прорабу", pro.get(f"/api/rebar/positions/{mv['id']}").status_code, 200)

    # ------------------------------------------------------------------ #
    s.section("материалы «Арматура А500/А240 Ø8–28»")
    rmt = eng.get("/api/rebar/materials")
    s.status("GET /api/rebar/materials 200", rmt, 200)
    mt = rmt.json()
    s.eq("материалов арматуры", mt["count"], MATERIALS)
    m0 = mt["items"][0]
    for f in ("id", "name", "diameter", "grade", "weight_per_meter", "planned", "manufactured",
              "installed", "remaining", "is_active"):
        s.check(f"поле материала «{f}»", f in m0, str(list(m0.keys())))
    s.check("название содержит «Арматура»",
            all("арматура" in x["name"].lower() for x in mt["items"]),
            str([x["name"] for x in mt["items"]][:3]))
    s.eq("классы материалов", {x["grade"] for x in mt["items"]}, {"А240", "А500"})
    s.eq("диаметры Ø8–28", {float(x["diameter"]) for x in mt["items"]},
         {8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 25.0, 28.0})
    s.check("вес 1 м по ГОСТ (0,00617·d²)",
            all(abs(float(x["weight_per_meter"]) - 0.00617 * float(x["diameter"]) ** 2)
                < 0.02 * float(x["weight_per_meter"]) + 0.005 for x in mt["items"]),
            str([(x["diameter"], x["weight_per_meter"]) for x in mt["items"]][:4]))
    m16 = next(x for x in mt["items"] if float(x["diameter"]) == 16 and x["grade"] == "А500")
    s.near("Ø16 А500 — 1,578 кг/м", m16["weight_per_meter"], 1.578, 0.001)
    s.check("остаток материала = проект − смонтировано",
            all(abs(float(x["remaining"]) - (float(x["planned"]) - float(x["installed"])))
                < 0.15 for x in mt["items"]))
    s.near("план по материалам = плану свода", sum(float(x["planned"]) for x in mt["items"]),
           k["planned"], 1)
    s.near("изготовлено по материалам = позициям свода (привязанный журнал)",
           sum(float(x["manufactured"]) for x in mt["items"]),
           float(al["totals"]["manufactured"]), 1)
    s.near("изготовлено по материалам + непривязанные = журналу цеха",
           sum(float(x["manufactured"]) for x in mt["items"]) + diff, k["manufactured"], 1)
    s.check("все материалы активны", all(x["is_active"] for x in mt["items"]))

    # ------------------------------------------------------------------ #
    s.section("фасетки фильтров")
    rf = eng.get("/api/rebar/facets")
    s.status("GET /api/rebar/facets 200", rf, 200)
    fc = rf.json()
    s.eq("альбомов в фасетках", len(fc["albums"]), ALBUMS)
    s.check("альбом фасетки: id/код/название/прежние шифры",
            all({"id", "code", "name", "former_codes"} <= set(x) for x in fc["albums"]))
    s.check("секций в фасетках ≤ 7", 0 < len(fc["sections"]) <= 7, str(len(fc["sections"])))
    s.eq("диаметры в фасетках", [float(x) for x in fc["diameters"]],
         [8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 25.0, 28.0])
    s.eq("классы в фасетках", sorted(fc["grades"]), ["А240", "А500"])
    s.check("в фасетках есть прежние шифры альбомов",
            any(x["former_codes"] for x in fc["albums"]),
            str([x["code"] for x in fc["albums"] if x["former_codes"]]))

    # ------------------------------------------------------------------ #
    s.section("экспорт реестра позиций")
    rx = eng.get("/api/rebar/export")
    s.check("GET /api/rebar/export — xlsx", rx.status_code == 200 and rx.content[:2] == b"PK",
            str(rx.status_code))
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(rx.content))
    s.eq("лист «Свод армирования»", wb.sheetnames, ["Свод армирования"])
    ws = wb[wb.sheetnames[0]]
    s.check("в файле все 2018 позиций", ws.max_row >= POSITIONS + 4, str(ws.max_row))
    txt = _texts(ws)
    s.check("шапка реестра", all(h in txt for h in
                                ("Альбом РД", "Секция", "Конструктив", "Элемент", "Поз.", "Ø",
                                 "Класс", "Длина, м", "Кол-во, шт", "Вес 1 м, кг", "Объём работ по РД (кг)",
                                 "Готовность, %")), str(txt[:16]))
    s.check("в шапке количество позиций", any("2018" in t for t in txt),
            str([t for t in txt if "озиц" in t][:2]))
    s.check("в файле шифр альбома", any("КЖ-15.1" in t for t in txt))
    rxf = eng.get("/api/rebar/export", params={"album_code": "КЖ-15.1"})
    wbf = load_workbook(io.BytesIO(rxf.content))
    s.check("экспорт с фильтром меньше полного",
            wbf[wbf.sheetnames[0]].max_row < ws.max_row,
            f"{wbf[wbf.sheetnames[0]].max_row} < {ws.max_row}")
    txtf = _texts(wbf[wbf.sheetnames[0]])
    s.check("в фильтрованном экспорте только КЖ-15.1",
            all("КЖ-15.1" in t for t in txtf if t.startswith("КЖ") or t.startswith("КМ")),
            str(sorted({t for t in txtf if t.startswith(("КЖ", "КМ"))})[:5]))
    s.eq("экспорт доступен менеджеру", mgr.get("/api/rebar/export").status_code, 200)

    # ------------------------------------------------------------------ #
    s.section("пересчёт, перезагрузка и права")
    rr = adm.post("/api/rebar/recalc")
    s.status("POST /api/rebar/recalc (админ)", rr, 200)
    n = rr.json()["positions"]
    s.check("пересчёт обновил позиции с движением", 0 < n <= POSITIONS, str(n))
    k2 = eng.get("/api/rebar/kpi").json()
    s.near("после пересчёта KPI не изменился (план)", k2["planned"], k["planned"], 0.5)
    s.near("после пересчёта изготовлено то же", k2["manufactured"], k["manufactured"], 0.5)
    s.near("после пересчёта смонтировано то же", k2["installed"], k["installed"], 0.5)
    mv2 = eng.get(f"/api/rebar/positions/{mv['id']}").json()
    s.near("пересчёт идемпотентен по позиции", float(mv2["manufactured_weight"]),
           float(mv["manufactured_weight"]), 0.05)

    rl = adm.post("/api/rebar/reload")
    s.status("POST /api/rebar/reload (админ)", rl, 200)
    st = rl.json()["stats"]
    s.eq("reload: позиций", st["positions"], POSITIONS)
    s.eq("reload: альбомов", st["albums"], ALBUMS)
    s.near("reload: план", st["planned_weight"], PLANNED_TOTAL, 1)
    s.eq("reload идемпотентен — создано 0", st["created"], 0)
    k3 = eng.get("/api/rebar/kpi").json()
    s.eq("после reload позиций то же", k3["positions"], POSITIONS)
    s.near("после reload план тот же", k3["planned"], PLANNED_TOTAL, 1)
    s.near("после reload изготовлено то же", k3["manufactured"], k["manufactured"], 0.5)
    s.near("после reload смонтировано то же", k3["installed"], k["installed"], 0.5)

    for label, cl in (("инженер", eng), ("прораб", pro), ("менеджер", mgr)):
        s.eq(f"recalc запрещён ({label}) — 403", cl.post("/api/rebar/recalc").status_code, 403)
        s.eq(f"reload запрещён ({label}) — 403", cl.post("/api/rebar/reload").status_code, 403)
    s.eq("без токена recalc — 401", s.client().post("/api/rebar/recalc").status_code, 401)

    s.section("журнал аудита по пересчётам")
    au = adm.get("/api/audit", params={"action": "rebar_recalc", "limit": 5}).json()
    s.check("в аудите есть rebar_recalc", au["total"] >= 1
            and au["items"][0]["action"] == "rebar_recalc", str(au["total"]))
    s.eq("автор записи аудита — admin", au["items"][0]["user"], "admin")
    s.check("в аудите есть rebar_reload",
            adm.get("/api/audit",
                    params={"action": "rebar_reload", "limit": 5}).json()["total"] >= 1)
    s.check("detail аудита хранит число позиций",
            isinstance(au["items"][0]["detail"], dict)
            and "positions" in au["items"][0]["detail"], str(au["items"][0]["detail"]))
    s.eq("аудит недоступен прорабу — 403",
         pro.get("/api/audit").status_code, 403)

    for c in (eng, adm, pro, mgr):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s08_rebar", "Свод армирования: позиции, альбомы, материалы, экспорт"),
                 body))
