"""Набор 12 — табель сотрудников рабочих специальностей: часы за смену / неделю /
месяц / весь период, места выполнения работ, прорабы по дням, фильтры, сортировка,
пагинация и экспорт XLSX (свод + лист «По дням»)."""
from __future__ import annotations

import io
import pathlib
import sys
from datetime import date, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run, today  # noqa: E402

URL = "/api/headcount/timesheet"
ITEM_KEYS = {"worker_id", "full_name", "speciality", "organization", "personnel_number",
             "hours_day", "hours_week", "hours_month", "hours_all", "hours_period",
             "days", "absences", "places", "foremen", "days_rows"}
DAY_KEYS = {"date", "shift", "foreman_id", "foreman", "present", "hours",
            "absence_reason", "section", "album", "work_place", "report_id", "report_status"}
KPI_KEYS = {"workers", "hours_period", "hours_day", "hours_week", "hours_month",
            "hours_all", "person_days", "absences"}


def _rows(d: dict) -> list[dict]:
    return [x for i in d["items"] for x in i["days_rows"]]


def body(s: Suite) -> None:
    eng = s.client("engineer")
    adm = s.client("admin")
    mgr = s.client("manager")
    pro = s.client("prorab")
    shop = s.client("shop_foreman")
    anon = s.client()
    # on_date = вчера: демо-сид покрывает диапазон «вчера … N дней назад»
    # (сегодняшнего дня в данных нет), иначе 1-го числа любого месяца
    # period=month даёт пустую выборку и набор ложно падает.
    D = today() - timedelta(days=1)
    P = {"on_date": D.isoformat(), "period": "month", "limit": 1000}

    # ------------------------------------------------------------------ #
    s.section("доступ к табелю персонала (RBAC)")
    s.status("аноним → 401/403", anon.get(URL), (401, 403))
    s.status("прораб → 403", pro.get(URL), 403)
    s.status("прораб ЖБИ → 403", shop.get(URL), 403)
    s.status("инженер → 200", eng.get(URL, params=P), 200)
    s.status("админ → 200", adm.get(URL, params=P), 200)
    s.status("руководитель → 200", mgr.get(URL, params=P), 200)

    # ------------------------------------------------------------------ #
    s.section("структура ответа (период = месяц)")
    r = eng.get(URL, params=P)
    if not s.status("GET /api/headcount/timesheet 200", r, 200):
        return
    d = r.json()
    s.check("kpi содержит все ключи", KPI_KEYS <= set(d["kpi"]), str(sorted(d["kpi"])))
    s.check("facets: прорабы/секции/альбомы/организации/специальности",
            {"foremen", "sections", "albums", "organizations", "specialities"} <= set(d["facets"]))
    s.check("в выборке есть работники", len(d["items"]) > 0, str(len(d["items"])))
    s.check("все ключи строки на месте", all(ITEM_KEYS <= set(i) for i in d["items"]))
    s.check("все ключи дневной строки на месте",
            all(DAY_KEYS <= set(x) for x in _rows(d)))
    s.eq("total совпадает с числом строк", d["total"], len(d["items"]))
    s.eq("kpi.workers == total", d["kpi"]["workers"], d["total"])
    s.eq("period в ответе = month", d["period"], "month")
    s.check("границы месяца заполнены", bool(d["date_from"]) and bool(d["date_to"]),
            f'{d["date_from"]}..{d["date_to"]}')

    # ------------------------------------------------------------------ #
    s.section("согласованность часов и агрегатов")
    ok_buckets = all(i["hours_all"] >= i["hours_month"] - 0.05
                     and i["hours_month"] >= i["hours_week"] - 0.05
                     and i["hours_week"] >= i["hours_day"] - 0.05 for i in d["items"])
    s.check("весь ≥ месяц ≥ неделя ≥ смена (у каждого)", ok_buckets)
    s.check("period=month ⇒ часы за период = часы за месяц",
            all(abs(i["hours_period"] - i["hours_month"]) < 0.05 for i in d["items"]))
    s.near("kpi.hours_period = сумма по сотрудникам", d["kpi"]["hours_period"],
           sum(i["hours_period"] for i in d["items"]), 0.5)
    s.check("days = число уникальных дат явок",
            all(i["days"] == len({x["date"] for x in i["days_rows"] if x["present"]})
                for i in d["items"]))
    s.check("сумма дней по прорабам ≥ days",
            all(sum(f["days"] for f in i["foremen"]) >= i["days"] for i in d["items"]))
    s.check("у явки всегда есть прораб и часы",
            all(x["foreman"] and x["hours"] is not None
                for x in _rows(d) if x["present"]))
    s.check("дни отсортированы по убыванию даты",
            all([x["date"] for x in i["days_rows"]] == sorted((x["date"] for x in i["days_rows"]), reverse=True)
                for i in d["items"]))

    # ------------------------------------------------------------------ #
    s.section("периоды: смена / неделя / весь / произвольный")
    r1 = eng.get(URL, params={"on_date": D.isoformat(), "period": "day", "limit": 1000}).json()
    s.check("day: все строки за выбранную дату",
            all(x["date"] == D.isoformat() for x in _rows(r1)))
    s.check("day: часы за период = часы за смену",
            all(abs(i["hours_period"] - i["hours_day"]) < 0.05 for i in r1["items"]))
    mon = D - timedelta(days=D.weekday())
    r2 = eng.get(URL, params={"on_date": D.isoformat(), "period": "week", "limit": 1000}).json()
    s.eq("week: date_from = понедельник", r2["date_from"], mon.isoformat())
    s.eq("week: date_to = воскресенье", r2["date_to"], (mon + timedelta(days=6)).isoformat())
    s.check("week: строки внутри недели",
            all(mon.isoformat() <= x["date"] <= (mon + timedelta(days=6)).isoformat() for x in _rows(r2)))
    r3 = eng.get(URL, params={"on_date": D.isoformat(), "period": "all", "limit": 1000}).json()
    s.check("all: границы периода пустые", not r3["date_from"] and not r3["date_to"])
    s.check("all: часы за период = весь период",
            all(abs(i["hours_period"] - i["hours_all"]) < 0.05 for i in r3["items"]))
    f0, f1 = (D - timedelta(days=10)).isoformat(), (D - timedelta(days=3)).isoformat()
    r4 = eng.get(URL, params={"on_date": D.isoformat(), "date_from": f0, "date_to": f1,
                              "limit": 1000}).json()
    s.eq("custom: period переключён", r4["period"], "custom")
    s.check("custom: строки внутри диапазона",
            all(f0 <= x["date"] <= f1 for x in _rows(r4)))

    # ------------------------------------------------------------------ #
    s.section("фильтры")
    rs = eng.get(URL, params={**P, "shift": "day"}).json()
    s.check("shift=day: только дневные смены", all(x["shift"] == "day" for x in _rows(rs)))
    fid = d["facets"]["foremen"][0]["id"]
    fname = d["facets"]["foremen"][0]["title"]
    rf = eng.get(URL, params={**P, "foreman_id": fid}).json()
    s.check("foreman_id: строки только этого прораба",
            rf["items"] and all(x["foreman_id"] == fid for x in _rows(rf)))
    s.check("foreman_id: в гранях только он",
            [f["id"] for f in rf["facets"]["foremen"]] == [fid], fname)
    sid = d["facets"]["sections"][0]["id"]
    stitle = d["facets"]["sections"][0]["title"]
    rsec = eng.get(URL, params={**P, "section_id": sid}).json()
    s.check("section_id: все строки по секции",
            rsec["items"] and all(x["section"] == stitle for x in _rows(rsec)))
    oid = d["facets"]["organizations"][0]["id"]
    otitle = d["facets"]["organizations"][0]["title"]
    ro = eng.get(URL, params={**P, "organization_id": oid}).json()
    s.check("organization_id: организация совпадает",
            ro["items"] and all(i["organization"] == otitle for i in ro["items"]))
    spid = d["facets"]["specialities"][0]["id"]
    rs2 = eng.get(URL, params={**P, "speciality_id": spid}).json()
    s.check("speciality_id: специальность совпадает",
            rs2["items"] and all(i["speciality"] == d["facets"]["specialities"][0]["title"]
                                 for i in rs2["items"]))
    surname = d["items"][0]["full_name"].split()[0]
    rq = eng.get(URL, params={**P, "search": surname}).json()
    s.check("search: найдено по фамилии", len(rq["items"]) > 0, surname)
    s.check("search: все результаты содержат запрос",
            all(surname.casefold() in i["full_name"].casefold() for i in rq["items"]))
    wid = d["items"][0]["worker_id"]
    rw = eng.get(URL, params={**P, "worker_id": wid}).json()
    s.eq("worker_id: ровно один сотрудник", len(rw["items"]), 1)
    s.eq("worker_id: тот самый", rw["items"][0]["worker_id"], wid)

    # ------------------------------------------------------------------ #
    s.section("сортировка и пагинация")
    rD = eng.get(URL, params={**P, "sort": "hours_all", "order": "desc"}).json()
    vals = [i["hours_all"] for i in rD["items"]]
    s.check("sort=hours_all desc: не возрастает", vals == sorted(vals, reverse=True))
    rA = eng.get(URL, params={**P, "sort": "name", "order": "asc"}).json()
    names = [i["full_name"].casefold() for i in rA["items"]]
    s.check("sort=name asc: не убывает", names == sorted(names))
    s.eq("сортировка отражена в ответе", (rA["sort"], rA["order"]), ("name", "asc"))
    p1 = eng.get(URL, params={**P, "limit": 5, "offset": 0}).json()
    p2 = eng.get(URL, params={**P, "limit": 5, "offset": 5}).json()
    s.eq("limit=5: не больше пяти строк", len(p1["items"]), 5)
    s.check("offset=5: страницы не пересекаются",
            not ({i["worker_id"] for i in p1["items"]} & {i["worker_id"] for i in p2["items"]}))
    s.eq("total не зависит от пагинации", p1["total"], p2["total"])
    s.status("недопустимая сортировка → 422",
             eng.get(URL, params={**P, "sort": "зарплата"}), 422)

    # ------------------------------------------------------------------ #
    s.section("экспорт XLSX")
    rx = eng.get(f"{URL}/export", params={"on_date": D.isoformat(), "period": "month"})
    if s.status("GET /timesheet/export 200", rx, 200):
        s.check("content-type xlsx",
                "spreadsheetml" in rx.headers.get("content-type", ""), rx.headers.get("content-type", ""))
        s.check("attachment с именем файла",
                "attachment" in rx.headers.get("content-disposition", "")
                and "tabel_personala" in rx.headers.get("content-disposition", ""))
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(rx.content))
        s.eq("два листа", wb.sheetnames, ["Табель персонала", "По дням"])
        ws = wb["Табель персонала"]
        head = [c.value for c in ws[5]]
        for want in ("ФИО", "Часы за смену", "Часы за неделю", "Часы за месяц",
                     "Часы за весь период", "Места выполнения работ", "Прорабы (дней)"):
            s.check(f"шапка свода: «{want}»", want in head, str(head))
        s.check("в своде есть данные", ws.max_row > 6, str(ws.max_row))
        body_txt = [str(c.value) for row in ws.iter_rows(min_row=6) for c in row if c.value]
        s.check("строка ИТОГО присутствует", "ИТОГО" in body_txt)
        ws2 = wb["По дням"]
        head2 = [c.value for c in ws2[5]]
        for want in ("Дата", "Смена", "ФИО", "Прораб", "Явка", "Место выполнения работ"):
            s.check(f"шапка «По дням»: «{want}»", want in head2, str(head2))
        s.check("лист «По дням» заполнен", ws2.max_row > 6, str(ws2.max_row))
    rx2 = eng.get(f"{URL}/export", params={"on_date": D.isoformat(), "period": "month",
                                           "search": surname})
    if s.status("экспорт с фильтром поиска 200", rx2, 200):
        from openpyxl import load_workbook
        wb2 = load_workbook(io.BytesIO(rx2.content))
        fios = [wb2["Табель персонала"].cell(row=i, column=1).value
                for i in range(6, wb2["Табель персонала"].max_row + 1)]
        fios = [f for f in fios if f and f != "ИТОГО"]
        s.check("экспорт учитывает search", fios and all(surname.casefold() in f.casefold() for f in fios),
                str(fios[:3]))
    s.status("экспорт недоступен прорабу", pro.get(f"{URL}/export"), 403)

    for c in (eng, adm, mgr, pro, shop, anon):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s12_worker_timesheet",
                       "Табель рабочих: часы по периодам, места, прорабы по дням, фильтры, XLSX"), body))
