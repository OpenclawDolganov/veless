"""Набор 10 — склад арматуры: остаток = изготовлено цехом − смонтировано линией,
четыре разреза (секции, альбомы РД, тип Ø+класс, позиция), детализация, фильтры,
автоматический пересчёт при движении журнала и фактов, экспорт."""
from __future__ import annotations

import io
import pathlib
import sys
from datetime import timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, today, uid  # noqa: E402

D = today() - timedelta(days=24)          # вне окна демо-данных
POSITIONS = 2018
PLAN_TOTAL = 6428809.3
SHOP_WEIGHT = 339542.6
UNLINKED_WEIGHT = 1488.4
UNLINKED_RECORDS = 1
CUTS = ("section", "album", "type", "position")
TITLES = {
    "section": "Остатки арматуры по секциям и подобъектам",
    "album": "Остатки арматуры по альбомам РД",
    "type": "Остатки арматуры по типу (Ø + класс)",
    "position": "Остатки арматуры по каждой позиции",
}


def _texts(ws) -> list[str]:
    out = []
    for row in ws.iter_rows(values_only=True):
        for c in row:
            if c is not None:
                out.append(str(c))
    return out


def _row_fields(s: Suite, row: dict, label: str) -> None:
    for f in ("key", "title", "planned_count", "planned_weight", "manufactured_count",
              "manufactured_weight", "installed_count", "installed_weight", "positions",
              "remaining_count", "remaining_weight", "install_percent", "plan_percent"):
        s.check(f"{label}: поле «{f}»", f in row, str(list(row.keys())))


def body(s: Suite) -> None:
    eng = s.client("engineer")
    adm = s.client("admin")
    pro = s.client("prorab")
    shop = s.client("shop_foreman")
    mgr = s.client("manager")

    # ------------------------------------------------------------------ #
    s.section("KPI склада")
    r = eng.get("/api/rebar/stock/kpi")
    if not s.status("GET /api/rebar/stock/kpi 200", r, 200):
        return
    k = r.json()
    s.eq("складской остаток неизвестен без приходов и выдач", k["stock_weight"], None)
    rk = eng.get("/api/rebar/kpi").json()
    s.eq("позиций на складе", k["positions"], POSITIONS)
    s.near("план, кг", k["planned_weight"], PLAN_TOTAL, 1)
    s.check("план, шт > 0", float(k["planned_count"]) > 0, str(k["planned_count"]))
    s.near("изготовлено = журналу цеха", k["manufactured_weight"], SHOP_WEIGHT, 0.5)
    s.near("изготовлено = KPI свода армирования", k["manufactured_weight"],
           rk["manufactured"], 0.5)
    s.near("смонтировано = KPI свода армирования", k["installed_weight"], rk["installed"], 0.5)
    s.near("остаток = объём по рд − смонтировано", k["remaining_weight"],
           k["planned_weight"] - k["installed_weight"], 0.2)
    s.near("остаток в штуках = объём по рд − смонтировано", k["remaining_count"],
           k["planned_count"] - k["installed_count"], 0.2)
    s.near("% монтажа = смонтировано/проект", k["install_percent"],
           k["installed_weight"] / k["planned_weight"] * 100, 0.05)
    s.near("% плана = смонтировано/план", k["plan_percent"],
           k["installed_weight"] / k["planned_weight"] * 100, 0.05)
    s.eq("непривязанных записей цеха", k["unlinked"]["records"], UNLINKED_RECORDS)
    s.near("вес выпуска без привязки", k["unlinked"]["weight"], UNLINKED_WEIGHT, 0.5)
    s.check("остаток неотрицательный", k["remaining_weight"] >= -0.5, str(k["remaining_weight"]))
    for label, cl in (("прораб", pro), ("менеджер", mgr), ("мастер цеха", shop), ("админ", adm)):
        s.eq(f"KPI склада доступен ({label})", cl.get("/api/rebar/stock/kpi").status_code, 200)
    s.eq("KPI склада без токена — 401", s.client().get("/api/rebar/stock/kpi").status_code, 401)

    # ------------------------------------------------------------------ #
    s.section("фасетки фильтров склада")
    rf = eng.get("/api/rebar/stock/facets")
    s.status("GET /api/rebar/stock/facets 200", rf, 200)
    fc = rf.json()
    s.check("секций в фасетках ≤ 7", 0 < len(fc["sections"]) <= 7, str(len(fc["sections"])))
    s.eq("альбомов в фасетках", len(fc["albums"]), 18)
    s.eq("диаметры", [float(x) for x in fc["diameters"]],
         [8.0, 10.0, 12.0, 14.0, 16.0, 18.0, 20.0, 22.0, 25.0, 28.0])
    s.eq("классы", sorted(fc["grades"]), ["А240", "А500"])
    s.check("в фасетках поля id/name/code",
            all({"id", "name"} <= set(x) for x in fc["sections"])
            and all({"id", "code", "name"} <= set(x) for x in fc["albums"]))

    # ------------------------------------------------------------------ #
    s.section("разрез 1 — по секциям и подобъектам")
    rsec = eng.get("/api/rebar/stock/cuts/section")
    s.status("GET /api/rebar/stock/cuts/section 200", rsec, 200)
    sec = rsec.json()
    s.eq("код разреза", sec["cut"], "section")
    s.check("секций в разрезе ≤ 7", 0 < sec["count"] <= 7, str(sec["count"]))
    s.eq("число строк = count", len(sec["rows"]), sec["count"])
    _row_fields(s, sec["rows"][0], "разрез «секции»")
    s.check("ключи строк формата s{id}", all(x["key"].startswith("s") for x in sec["rows"]),
            str([x["key"] for x in sec["rows"]]))
    s.check("названия секций из справочника",
            all(x["title"] for x in sec["rows"]), str([x["title"] for x in sec["rows"]]))
    names = {x["name"] for x in fc["sections"]}
    s.check("заголовки строк = названиям секций",
            all(x["title"] in names or "Без секции" in x["title"] for x in sec["rows"]),
            str([x["title"] for x in sec["rows"]]))
    s.check("у строк есть вложенные альбомы", all("children" in x for x in sec["rows"]),
            str(list(sec["rows"][0].keys())))
    s.check("сумма альбомов = строке секции",
            all(abs(sum(float(c["manufactured_weight"]) for c in x["children"])
                    - float(x["manufactured_weight"])) < 0.2
                and sum(int(c["positions"]) for c in x["children"]) == int(x["positions"])
                for x in sec["rows"]),
            str([(x["title"], x["manufactured_weight"],
                  [c["manufactured_weight"] for c in x["children"]]) for x in sec["rows"]][:2]))
    s.check("остаток = объём по рд − смонтировано (секции)",
            all(abs(float(x["remaining_weight"])
                    - (float(x["planned_weight"]) - float(x["installed_weight"]))) < 0.2
                for x in sec["rows"]))
    s.check("% монтажа согласован (секции)",
            all(abs(float(x["install_percent"])
                    - (float(x["installed_weight"]) / float(x["planned_weight"]) * 100
                       if float(x["planned_weight"]) else 0)) < 0.05 for x in sec["rows"]))
    s.near("план по секциям = плану склада", sec["total"]["planned_weight"],
           k["planned_weight"], 1)
    s.near("изготовлено по позициям + непривязанное = KPI",
           sec["total"]["manufactured_weight"] + k["unlinked"]["weight"],
           k["manufactured_weight"], 1)
    s.eq("позиций по секциям = 2018", sec["total"]["positions"], POSITIONS)
    s.near("KPI вложен в ответ разреза", sec["kpi"]["manufactured_weight"],
           k["manufactured_weight"], 0.5)
    s.eq("непривязанный выпуск приложен к разрезу", sec["unlinked"]["records"],
         UNLINKED_RECORDS)

    # ------------------------------------------------------------------ #
    s.section("разрез 2 — по альбомам РД")
    ralb = eng.get("/api/rebar/stock/cuts/album")
    s.status("GET /api/rebar/stock/cuts/album 200", ralb, 200)
    alb = ralb.json()
    s.eq("код разреза", alb["cut"], "album")
    s.eq("альбомов в разрезе", alb["count"], 18)
    _row_fields(s, alb["rows"][0], "разрез «альбомы»")
    s.check("ключи строк формата a{id}", all(x["key"].startswith("a") for x in alb["rows"]),
            str([x["key"] for x in alb["rows"]][:4]))
    s.check("в заголовке шифр альбома", all("КЖ" in x["title"] or "КМ" in x["title"]
                                           for x in alb["rows"]),
            str([x["title"] for x in alb["rows"]][:3]))
    s.check("в заголовке указаны прежние шифры",
            any("прежние шифры" in x["title"] for x in alb["rows"]),
            str([x["title"] for x in alb["rows"] if "прежние" in x["title"]][:1]))
    s.eq("позиций по альбомам = 2018", alb["total"]["positions"], POSITIONS)
    s.near("план по альбомам = плану склада", alb["total"]["planned_weight"],
           k["planned_weight"], 1)
    s.near("изготовлено по альбомам = разрезу секций", alb["total"]["manufactured_weight"],
           sec["total"]["manufactured_weight"], 0.5)
    s.check("остаток = объём по рд − смонтировано (альбомы)",
            all(abs(float(x["remaining_weight"])
                    - (float(x["planned_weight"]) - float(x["installed_weight"]))) < 0.2
                for x in alb["rows"]))
    ra_sum = eng.get("/api/rebar/albums").json()
    s.near("изготовлено по альбомам = своду армирования", alb["total"]["manufactured_weight"],
           ra_sum["totals"]["manufactured"], 0.5)
    s.near("смонтировано по альбомам = своду армирования", alb["total"]["installed_weight"],
           ra_sum["totals"]["installed"], 0.5)
    s.near("остаток склада = остатку свода армирования", alb["total"]["remaining_weight"],
           ra_sum["totals"]["remaining"], 0.5)

    # ------------------------------------------------------------------ #
    s.section("разрез 3 — по типу арматуры (Ø + класс)")
    rtyp = eng.get("/api/rebar/stock/cuts/type")
    s.status("GET /api/rebar/stock/cuts/type 200", rtyp, 200)
    typ = rtyp.json()
    s.eq("код разреза", typ["cut"], "type")
    s.check("типов арматуры ≤ 20", 0 < typ["count"] <= 20, str(typ["count"]))
    _row_fields(s, typ["rows"][0], "разрез «тип»")
    s.check("заголовки «Арматура А500 Ø16»",
            all(x["title"].startswith("Арматура ") and "Ø" in x["title"] for x in typ["rows"]),
            str([x["title"] for x in typ["rows"]][:3]))
    s.check("ключи формата t{Ø}-{класс}",
            all(x["key"].startswith("t") and "-" in x["key"] for x in typ["rows"]),
            str([x["key"] for x in typ["rows"]][:4]))
    s.check("внутри типа — позиции", all(x.get("children") for x in typ["rows"]),
            str([len(x.get("children") or []) for x in typ["rows"]][:5]))
    s.check("сумма позиций = строке типа",
            all(abs(sum(float(c["planned_weight"]) for c in x["children"])
                    - float(x["planned_weight"])) < 0.5 for x in typ["rows"]))
    s.eq("позиций по типам = 2018", typ["total"]["positions"], POSITIONS)
    s.near("план по типам = плану склада", typ["total"]["planned_weight"], k["planned_weight"], 1)
    t16 = next(x for x in typ["rows"] if x["title"].endswith("Ø16"))
    g16 = t16["title"].split()[1]
    pos16 = eng.get("/api/rebar/positions",
                    params={"diameter": 16, "grade": g16, "limit": 3000}).json()
    s.eq(f"позиций типа «{t16['title']}» = позициям свода Ø16 {g16}",
         t16["positions"], pos16["total"])
    s.near(f"план типа «{t16['title']}» = плану позиций свода", t16["planned_weight"],
           pos16["totals"]["planned"], 0.5)
    s.near(f"изготовлено типа «{t16['title']}» = позициям свода", t16["manufactured_weight"],
           pos16["totals"]["manufactured"], 0.5)
    s.near(f"смонтировано типа «{t16['title']}» = позициям свода", t16["installed_weight"],
           pos16["totals"]["installed"], 0.5)
    s.check("внутри типа — конструктив/элемент/поз.",
            all(c["title"] for c in t16["children"]), str(t16["children"][:1]))

    # ------------------------------------------------------------------ #
    s.section("разрез 4 — по каждой позиции")
    rpos = eng.get("/api/rebar/stock/cuts/position")
    s.status("GET /api/rebar/stock/cuts/position 200", rpos, 200)
    pos = rpos.json()
    s.eq("код разреза", pos["cut"], "position")
    s.eq("позиций в разрезе", pos["count"], POSITIONS)
    _row_fields(s, pos["rows"][0], "разрез «позиция»")
    s.check("заголовок позиции: альбом / конструктив / элемент / поз. / Ø класс",
            all("поз." in x["title"] and "Ø" in x["title"] for x in pos["rows"][:50]),
            str([x["title"] for x in pos["rows"][:2]]))
    s.check("ключ строки = id позиции", all(x["key"].isdigit() for x in pos["rows"][:50]))
    s.near("план разреза позиций = плану склада", pos["total"]["planned_weight"],
           k["planned_weight"], 1)
    s.near("изготовлено по позициям = журналу без непривязанных",
           pos["total"]["manufactured_weight"], SHOP_WEIGHT - UNLINKED_WEIGHT, 1)
    s.check("остаток = объём по рд − смонтировано (позиции)",
            all(abs(float(x["remaining_weight"])
                    - (float(x["planned_weight"]) - float(x["installed_weight"]))) < 0.2
                for x in pos["rows"]))

    # ------------------------------------------------------------------ #
    s.section("фильтры разрезов")
    sid = fc["sections"][0]["id"]
    fs = eng.get("/api/rebar/stock/cuts/section", params={"section_id": sid}).json()
    s.check("фильтр по секции сужает разрез", fs["count"] <= 1
            and fs["total"]["positions"] <= POSITIONS, str(fs["count"]))
    s.eq("в разрезе только выбранная секция", fs["rows"][0]["key"], f"s{sid}")
    ks = eng.get("/api/rebar/stock/kpi", params={"section_id": sid}).json()
    s.eq("KPI с фильтром = разрезу", ks["positions"], fs["total"]["positions"])
    s.near("план KPI с фильтром = разрезу", ks["planned_weight"],
           fs["total"]["planned_weight"], 0.5)
    aid = fc["albums"][0]["id"]
    fa = eng.get("/api/rebar/stock/cuts/album", params={"album_id": aid}).json()
    s.eq("фильтр по альбому — одна строка", fa["count"], 1)
    fd = eng.get("/api/rebar/stock/cuts/type", params={"diameter": 16}).json()
    s.check("фильтр по Ø16", fd["count"] >= 1
            and all("Ø16" in x["title"] for x in fd["rows"]),
            str([x["title"] for x in fd["rows"]][:4]))
    fg = eng.get("/api/rebar/stock/cuts/type", params={"grade": "а500"}).json()
    s.check("фильтр по классу (регистр не важен)", fg["count"] >= 1
            and all("А500" in x["title"] for x in fg["rows"]),
            str([x["title"] for x in fg["rows"]][:4]))
    fm = eng.get("/api/rebar/stock/cuts/position", params={"only_moving": True}).json()
    s.check("only_moving — только позиции с движением",
            0 < fm["count"] < POSITIONS
            and all(float(x["manufactured_count"]) or float(x["installed_count"])
                    for x in fm["rows"]), str(fm["count"]))
    fq = eng.get("/api/rebar/stock/cuts/position", params={"search": "КЖ-15.1"}).json()
    s.check("поиск по шифру альбома", fq["count"] >= 1
            and all("КЖ-15.1" in x["title"] for x in fq["rows"]), str(fq["count"]))
    s.eq("неизвестный разрез — 404", eng.get("/api/rebar/stock/cuts/unknown").status_code, 404)
    s.check("в ответе 404 есть русское пояснение",
            "не найден" in str(eng.get("/api/rebar/stock/cuts/unknown").json()["detail"]).lower(),
            str(eng.get("/api/rebar/stock/cuts/unknown").json()["detail"]))

    # ------------------------------------------------------------------ #
    s.section("детализация строки разреза")
    dsec = eng.get("/api/rebar/stock/detail", params={"cut": "section", "key": f"s{sid}"})
    s.status("детализация секции — 200", dsec, 200)
    ds = dsec.json()
    s.check("в детализации альбомы и позиции", "albums" in ds and "positions" in ds,
            str(list(ds.keys())))
    s.near("план альбомов детализации = строке разреза",
           sum(float(x["planned_weight"]) for x in ds["albums"]),
           float(fs["rows"][0]["planned_weight"]), 0.5)
    dalb = eng.get("/api/rebar/stock/detail", params={"cut": "album", "key": f"a{aid}"}).json()
    s.check("детализация альбома — позиции", len(dalb["positions"]) >= 1
            and dalb["total"]["positions"] >= 1, str(dalb.get("total")))
    dt = eng.get("/api/rebar/stock/detail",
                 params={"cut": "type", "key": t16["key"]}).json()
    s.check("детализация типа — позиции", len(dt["positions"]) >= 1
            and all("Ø16" in x["title"] for x in dt["positions"][:20]),
            str([x["title"] for x in dt["positions"]][:2]))
    s.eq("детализация разреза «позиция» не поддерживается — 404",
         eng.get("/api/rebar/stock/detail", params={"cut": "position", "key": "1"}).status_code,
         404)

    # ------------------------------------------------------------------ #
    s.section("автоматический пересчёт при движении")
    ps = shop.get("/api/rebar/shop/positions-search", params={"q": "КЖ-15.1", "limit": 1}).json()
    pid = ps["items"][0]["id"]
    pfull = eng.get(f"/api/rebar/positions/{pid}").json()
    w10 = round(10 * float(pfull["length"]) * float(pfull["weight_per_meter"]), 3)
    type_title = f"Ø{int(float(pfull['diameter']))}"
    before = eng.get("/api/rebar/stock/kpi").json()
    row_before = next(x for x in eng.get("/api/rebar/stock/cuts/position").json()["rows"]
                      if x["key"] == str(pid))
    type_before = next(x for x in eng.get("/api/rebar/stock/cuts/type").json()["rows"]
                       if type_title in x["title"] and pfull["grade"] in x["title"])

    rsh = shop.post("/api/rebar/shop/records", json={
        "record_date": today().isoformat(), "position_id": pid, "count": 10,
        "brigade": "Арматурный цех", "shift": "day", "client_uid": uid("stock"),
        "note": "Тест: склад"})
    s.status("запись цеха создана — 201", rsh, 201)
    shid = rsh.json()["id"]
    after = eng.get("/api/rebar/stock/kpi").json()
    s.near("изготовлено на складе выросло", after["manufactured_weight"],
           before["manufactured_weight"] + w10, 0.6)
    s.near("выпуск не меняет остаток монтажа", after["remaining_weight"],
           before["remaining_weight"], 0.6)
    row_after = next(x for x in eng.get("/api/rebar/stock/cuts/position").json()["rows"]
                     if x["key"] == str(pid))
    s.near("изготовлено по позиции выросло", row_after["manufactured_weight"],
           float(row_before["manufactured_weight"]) + w10, 0.6)
    type_row_after = next(x for x in eng.get("/api/rebar/stock/cuts/type").json()["rows"]
                          if type_title in x["title"] and pfull["grade"] in x["title"])
    s.near("изготовлено по типу Ø+класс выросло", type_row_after["manufactured_weight"],
           float(type_before["manufactured_weight"]) + w10, 0.6)
    s.near("позиций в типе не изменилось", type_row_after["positions"],
           type_before["positions"], 0)
    s.near("позиция вошла в разрез «только с движением»",
           sum(1 for x in eng.get("/api/rebar/stock/cuts/position",
                                  params={"only_moving": True}).json()["rows"]
               if x["key"] == str(pid)), 1, 0)

    wts = eng.get("/api/refs/work-types").json()["items"]
    rebar_wt = next(w for w in wts if w.get("is_rebar"))
    rf = pro.post("/api/facts", json={
        "work_type_id": rebar_wt["id"], "fact_date": D.isoformat(), "shift": "day",
        "album_id": pfull["album_id"], "section_id": pfull["section_id"],
        "description": "Тест: монтаж каркасов", "client_uid": uid("mont"),
        "rebar_items": [{"position_id": pid, "count": 4}]})
    s.status("факт армирования создан — 201", rf, 201)
    fid = rf.json()["id"]
    w4 = round(4 * float(pfull["length"]) * float(pfull["weight_per_meter"]), 3)
    s.near("объём факта = весу смонтированных деталей", rf.json()["volume"], w4, 0.6)
    ins = eng.get("/api/rebar/stock/kpi").json()
    s.near("смонтировано на складе выросло", ins["installed_weight"],
           after["installed_weight"] + w4, 0.6)
    s.near("остаток уменьшился на смонтированный вес", ins["remaining_weight"],
           after["remaining_weight"] - w4, 0.6)
    row_ins = next(x for x in eng.get("/api/rebar/stock/cuts/position").json()["rows"]
                   if x["key"] == str(pid))
    s.near("смонтировано по позиции выросло", row_ins["installed_weight"],
           float(row_after["installed_weight"]) + w4, 0.6)
    s.check("% монтажа позиции пересчитан",
            float(row_ins["install_percent"]) > float(row_after["install_percent"]),
            f"{row_after['install_percent']} → {row_ins['install_percent']}")
    s.near("склад сходится со сводом армирования после движения",
           ins["manufactured_weight"], eng.get("/api/rebar/kpi").json()["manufactured"], 0.5)

    pro.delete(f"/api/facts/{fid}")
    shop.delete(f"/api/rebar/shop/records/{shid}")
    fin = eng.get("/api/rebar/stock/kpi").json()
    s.near("после удаления движения изготовлено вернулось", fin["manufactured_weight"],
           before["manufactured_weight"], 0.6)
    s.near("после удаления движения смонтировано вернулось", fin["installed_weight"],
           before["installed_weight"], 0.6)
    row_fin = next(x for x in eng.get("/api/rebar/stock/cuts/position").json()["rows"]
                   if x["key"] == str(pid))
    s.near("позиция вернулась к исходным значениям", row_fin["manufactured_weight"],
           float(row_before["manufactured_weight"]), 0.6)

    # ------------------------------------------------------------------ #
    s.section("экспорт разрезов склада")
    from openpyxl import load_workbook
    for cut in CUTS:
        rx = eng.get("/api/rebar/stock/export", params={"cut": cut})
        s.check(f"экспорт разреза «{cut}» — xlsx",
                rx.status_code == 200 and rx.content[:2] == b"PK", str(rx.status_code))
        wb = load_workbook(io.BytesIO(rx.content))
        s.eq(f"лист «Склад» ({cut})", wb.sheetnames, ["Склад"])
        txt = _texts(wb["Склад"])
        s.check(f"заголовок разреза ({cut})", any(TITLES[cut] in t for t in txt), str(txt[:3]))
        s.check(f"в файле правило остатка ({cut})",
                any("объём по рд − смонтировано" in t.lower() for t in txt), str(txt[:4]))
        s.check(f"шапка колонок ({cut})",
                all(h in txt for h in ("Объём работ по РД (кг)", "Изготовлено, кг", "Смонтировано, кг",
                                       "Остаток монтажа, кг", "% монтажа", "Готовность по РД, %")), str(txt[:14]))
        s.check(f"строка ИТОГО ({cut})", "ИТОГО" in txt)
        s.check(f"выпуск без привязки вынесен отдельно ({cut})",
                any("без привязки" in t for t in txt),
                str([t for t in txt if "привяз" in t][:1]))
    rxf = eng.get("/api/rebar/stock/export", params={"cut": "album", "album_id": aid})
    wbf = load_workbook(io.BytesIO(rxf.content))
    s.check("экспорт с фильтром меньше полного",
            wbf["Склад"].max_row < 25, str(wbf["Склад"].max_row))
    s.eq("неизвестный разрез в экспорте — 404",
         eng.get("/api/rebar/stock/export", params={"cut": "nope"}).status_code, 404)
    s.eq("экспорт склада доступен прорабу",
         pro.get("/api/rebar/stock/export", params={"cut": "section"}).status_code, 200)

    for c in (eng, adm, pro, shop, mgr):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s10_stock", "Склад арматуры: 4 разреза, остаток, детализация, экспорт"),
                 body))
