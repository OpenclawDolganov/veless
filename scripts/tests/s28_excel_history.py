"""Construction history: re-import, source separation and tree inheritance."""
from io import BytesIO
from datetime import date
from pathlib import Path
import sys

from openpyxl import Workbook, load_workbook
from _harness import Suite, run


def concrete(code, amount):
    wb = Workbook()
    wb.active.title = "Прогресс"
    plan = wb.create_sheet("Свод")
    plan.append(["Раздел", "Конструктив", "Позиция", "Работа", "Ось", "Отметка", "Класс",
                 "Проект_м3", "Выполнение_м3"])
    plan.append([code, "Стена", "Ст1", "Бетонирование", "1–2", "+0.00", "B30", 100, amount])
    fact = wb.create_sheet("Факт")
    fact.append(["Раздел", "Конструктив", "Позиция", "Работа", "Ось", "Отметка", "Класс", "Дата",
                 "День/ночь", "м3 по РД", "м3 по накладным", "Прораб", "Примечание"])
    fact.append([code, "Стена (название в журнале)", "Ст1", "Бетонирование", "1–3", "+0.00", "B30",
                 date(2025, 1, 3), None, amount, amount + 1])
    fact.append(["НЕИЗВЕСТНЫЙ", "Стена", "Ст1", "Бетонирование", None, None, "B30",
                 date(2025, 1, 4), None, 17])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def rebar(code):
    wb = Workbook()
    wb.active.title = "Остатки склад"
    plan = wb.create_sheet("Свод")
    plan.append([None, None, None, 100])
    plan.append(["РД", "Конструктив", "Элемент", "Позиция", "Ø, мм", "Марка стали", "Длина поз., м",
                 "ВЕС ИТОГО ПО РД, кг", "ВЕС ВСЕГО, кг", "Смонтировано, кг", "Изготовлено, кг"])
    plan.append([code, "Стена", "Ст1", "Д1", 12, "А500", 2, 100, 98, 20, 30])
    plan.append([code, "Стена", "Ст1", "Д1", 12, "А500", 3, 200, 197, 0, 0])
    install = wb.create_sheet("Ежедневный отчет")
    install.sheet_state = "hidden"
    install.append(["Дата", "День/Ночь", "Подпункт КЖ", "Конструктив", "Элемент конструктива",
                    "Позиция Арматуры", "Ø, мм", "Марка стали", "Длина поз, м", "Кол-во по позициям",
                    "Итоговая Масса, кг", "Прораб", "Примечание"])
    install.append([date(2025, 1, 1), None, code, "Стена", "Ст1", "Д1", 12, "A500", 2, 10.1, 20])
    install.append([date(2025, 1, 2), None, code, "Стена", "Ст1", "Д1", 12, "A500", None, 10, 50])
    shop = wb.create_sheet("Цех")
    shop.append(["Дата", "Раздел КЖ", "Конструктив", "Элемент конструктива", "Позиция Арматуры",
                 "Ø, мм", "Марка стали", "Длина детали, м", "Кол-во, шт", "Итоговая Масса, кг"])
    shop.append([date(2025, 1, 1), code, "Стена", "Ст1", "Д1", 12, "А500", 2, 15, 30])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node.get("children", []))


def body(s):
    root = Path(__file__).resolve().parents[2]
    eng = s.client("engineer")
    foreman = s.client("prorab")
    site = eng.get("/api/sites").json()["items"][0]["id"]
    loc = eng.get("/api/work-places", params={"site_id": site}).json()
    old, new = loc["sections"][:2]
    album_payload = {"code": "КЖ-9901", "name": "Проверка истории Excel", "section_id": old["id"],
                     "former_codes": ["КЖ-9902"]}
    created = eng.post("/api/work-places/albums", json=album_payload)
    if not s.status("создание альбома с прежним шифром", created, 201):
        return
    aid = created.json()["id"]
    base = "/api/imports/history"
    destinations = eng.get(f"{base}/sites")
    if s.status("инженер получает объекты для импорта", destinations, 200):
        s.eq("для импорта доступны только идентификатор и название объекта",
             [(item["id"], set(item)) for item in destinations.json()["items"]], [(site, {"id", "name"})])
    s.status("прораб не получает настройки импорта", foreman.get(f"{base}/sites"), 403)

    def send(action, data, kind="concrete", client=eng, **extra):
        return client.post(f"{base}/{action}", params={"kind": kind, **extra},
                           files={"file": ("edition.xlsx", data)})

    def journal(kind="concrete"):
        return eng.get(base, params={"kind": kind}).json()

    def tree():
        d = eng.get("/api/object-tree").json()
        return {f"{n['type']}:{n['id']}": n for n in walk(d["tree"] + d["unattached"])}

    first = concrete("КЖ 9902", 24)
    s.status("прораб не может загрузить историю", send("preview", first, client=foreman), 403)
    s.status("явно указанный отсутствующий объект не подменяется стройплощадкой",
             send("preview", first, site_id=0), 404)
    before = send("preview", first)
    if not s.status("предпросмотр бетона", before, 200):
        return
    d = before.json()
    s.eq("старый запрос с идентификатором видит ту же площадку",
         send("preview", first, site_id=site).json().get("token"), d["token"])
    s.eq("лист «Свод» найден после «Прогресс»", d["streams"]["concrete_plan"]["accepted"], 1)
    s.eq("прежний шифр разрешён в ID альбома", {g["album_id"] for g in d["groups"]}, {aid})
    s.eq("неизвестный шифр показан с номером строки", d["issues"][0]["row_no"], 3)
    s.eq("предпросмотр не сохраняет ничего", journal()["count"], 0)
    s.eq("сопоставление явно помечено как прежний шифр", d["mapping"][0]["former"], True)
    s.status("привязка требует подтверждения", send("apply", first, token=d["token"], accept_issues=True), 422)
    s.status("исключения требуют подтверждения", send("apply", first, token=d["token"], confirm_mapping=True), 422)
    s.status("сервер перепроверяет ту же редакцию", send("apply", first, token="stale"), 409)
    r = send("apply", first, token=d["token"], accept_issues=True, confirm_mapping=True)
    if not s.status("подтверждение книги", r, 200):
        return
    s.eq("записаны только план и однозначный факт", journal()["count"], 2)
    s.eq("объём по накладным хранится отдельно", journal()["rows"][0]["details"]["delivery"], 25)
    s.eq("факт находится в правильной секции", tree()[f"section:{old['id']}"]["excel_history"]["concrete_fact"], 24)
    s.eq("остаток в секции следует за фактом", tree()[f"section:{old['id']}"]["excel_history"]["concrete_fact_balance"], 76)
    scopes = eng.get(f"/api/work-places/albums/{aid}").json()["excel_constructions"]
    s.eq("ключ бетона привязывает факт к конструктиву и осям из свода",
         [(row["name"], row["axis"], row["stats"]["concrete_fact_balance"]) for row in scopes],
         [("Стена", "1–2", 76)])
    again = send("preview", first).json()
    s.eq("та же книга распознана", again["unchanged"], True)
    s.eq("повтор не создаёт новую версию",
         send("apply", first, token=again["token"]).json(), {"revision": 1, "unchanged": True})

    second = concrete("КЖ-9901", 27)
    updated = send("preview", second).json()
    s.eq("изменённая редакция показывает удалённые или заменённые строки", updated["removed"], 2)
    s.status("альбом перенесён в другую секцию",
             eng.patch(f"/api/work-places/albums/{aid}", json=album_payload | {"section_id": new["id"]}), 200)
    s.status("путь поменялся после просмотра", send("apply", second, token=updated["token"], accept_issues=True), 409)
    updated = send("preview", second).json()
    r = send("apply", second, token=updated["token"], accept_issues=True, confirm_mapping=True)
    s.status("подтверждение обновлённой книги", r, 200)
    s.eq("публикуется только текущая редакция", journal()["count"], 2)
    t = tree()
    s.eq("старая секция не хранит историю альбома", t[f"section:{old['id']}"].get("excel_history"), None)
    s.eq("новая секция наследует план и факт", t[f"section:{new['id']}"]["excel_history"]["concrete_fact"], 27)
    work_types = eng.get("/api/refs/work-types", params={"limit": 100}).json()["items"]
    wt = next(row for row in work_types if row.get("is_concrete"))
    native = foreman.post("/api/facts", json={
        "site_id": site, "album_id": aid, "work_type_id": wt["id"], "volume": 31,
        "fact_date": "2025-01-03", "shift": "day",
    })
    if s.status("оперативный факт на ту же дату", native, 201):
        album = tree()[f"album:{aid}"]["excel_history"]
        s.eq("совпадающий факт не удваивается", album["concrete_fact_total"], 31)
        s.eq("пересечение сохранено как отдельная сумма", album["concrete_fact_overlap"], 27)
        s.eq("остаток альбома учитывает веб-факт один раз", album["concrete_fact_balance"], 69)
        scope = eng.get(f"/api/work-places/albums/{aid}").json()["excel_constructions"][0]
        s.eq("веб-факт без распределения не приписан конструкции", scope["stats"].get("concrete_fact_balance"), None)
        s.eq("источник Excel доступен в журнале", journal()["rows"][0]["web_overlap"], True)

    rbook = rebar("КЖ 9902")
    r = send("preview", rbook, kind="rebar")
    if s.status("предпросмотр арматуры", r, 200):
        rpreview = r.json()
        s.eq("без длины совпадение двух позиций исключено", rpreview["issues"][0]["row_no"], 3)
        s.eq("монтаж и цех читаются отдельно", [rpreview["streams"][k]["amount"]
                                              for k in ("rebar_install", "rebar_shop")], [20, 30])
        s.status("подтверждение арматуры", send("apply", rbook, kind="rebar", token=rpreview["token"],
                                                accept_issues=True, confirm_mapping=True), 200)
        album = tree()[f"album:{aid}"]["excel_history"]
        s.eq("массы по РД и журналам раздельно",
             [album[k] for k in ("rebar_plan", "rebar_install_total", "rebar_shop_total")], [300, 20, 30])
        s.eq("изготовление не сокращает остаток монтажа", album["rebar_install_balance"], 280)
        rebar_rows = journal("rebar")["rows"]
        install = next(r for r in rebar_rows if r["stream"] == "rebar_install")
        s.eq("журнал сохраняет точную позицию свода и дробное количество",
             [install["details"]["plan_row"], install["details"]["quantity"]], [3, 10.1])
        s.eq("загрузка арматуры не меняет редакцию бетона", journal()["batch"]["revision"], 2)

    third = concrete("КЖ-9901", 27)
    book = load_workbook(BytesIO(third))
    book["Свод"].append(["КЖ-9901", "Стена без проекта", "Ст2", "Бетонирование", None, None, "B30", None, 10])
    book["Факт"].append(["КЖ-9901", "Стена без проекта", "Ст2", "Бетонирование", None, None, "B30",
                         date(2025, 1, 5), None, 10])
    book["Факт"].append(["КЖ-9901", "Стена за рамками свода", "Ст3", "Бетонирование", None, None, "B30",
                         date(2025, 1, 6), None, 7])
    out = BytesIO()
    book.save(out)
    third = out.getvalue()
    prev = send("preview", third).json()
    s.eq("пробелы проекта показаны в предпросмотре",
         (prev["streams"]["concrete_plan"]["missing_plan"], prev["streams"]["concrete_fact"]["without_plan_row"]), (1, 1))
    s.status("загружены исходные факты без проектного объёма",
             send("apply", third, token=prev["token"], accept_issues=True, confirm_mapping=True), 200)
    album = eng.get(f"/api/work-places/albums/{aid}").json()
    stats = album["excel_history"]
    s.eq("работы без проекта входят в выполнение, но не уменьшают другой проект",
         [stats[k] for k in ("concrete_fact_total", "concrete_fact_without_plan", "concrete_fact_balance")], [48, 17, 69])
    s.eq("по конструкции без проекта нет фиктивного остатка",
         [(c["stats"].get("concrete_fact_balance"), c["stats"]["concrete_fact_total"])
          for c in album["excel_constructions"] if c["mark"] in ("Ст2", "Ст3")], [(None, 10), (None, 7)])

    unallocated = foreman.post("/api/facts", json={
        "site_id": site, "section_id": new["id"], "work_type_id": wt["id"], "volume": 8,
        "fact_date": "2025-01-06", "shift": "day",
    })
    if s.status("веб-факт секции без альбома", unallocated, 201):
        stats = tree()[f"album:{aid}"]["excel_history"]
        s.eq("объём секции нельзя назначить одному альбому автоматически",
             [stats["concrete_fact_unallocated_overlap"], stats.get("concrete_fact_balance")], [7, None])

    for kind, filename, counts, raw_amounts in [
        ("concrete", "Бетон.xlsx", {"concrete_plan": 402, "concrete_fact": 532},
         {"concrete_plan": 21708.795, "concrete_fact": 18178.935}),
        ("rebar", "Арматура.xlsx", {"rebar_plan": 2933, "rebar_install": 2467, "rebar_shop": 1268},
         {"rebar_plan": 4637124.067, "rebar_install": 1966786.908, "rebar_shop": 1033499.092}),
    ]:
        r = send("preview", (root / filename).read_bytes(), kind=kind)
        if s.status(f"исходная книга {kind} читается полностью", r, 200):
            s.eq(f"найдены листы и датированные строки {kind}",
                 {k: v["read"] for k, v in r.json()["streams"].items()}, counts)
            s.eq(f"проект и журналы {kind} сверены с исходными суммами",
                 {k: v["raw_amount"] for k, v in r.json()["streams"].items()}, raw_amounts)
            s.check("несопоставленный шифр выделен отдельно",
                    any(row["code"] == "КЖ-09" and row["reason"] == "missing" for row in r.json()["unmapped"]))

    admin = s.client("admin")
    if s.status("тестовый флаг активности площадки выключен",
                admin.patch(f"/api/sites/{site}", json={"is_active": False}), 200):
        try:
            s.eq("общий список не показывает неактивную площадку", eng.get("/api/sites").json()["items"], [])
            s.eq("старый клиент импорта по-прежнему видит площадку дерева",
                 [item["id"] for item in eng.get(f"{base}/sites").json()["items"]], [site])
            edition = concrete("КЖ-9901", 28)
            result = send("preview", edition)
            if s.status("предпросмотр без выбора площадки при выключенном флаге", result, 200):
                s.eq("альбом находится в дереве стройплощадки",
                     {g["album_id"] for g in result.json()["groups"]}, {aid})
                saved = send("apply", edition, token=result.json()["token"], accept_issues=True, confirm_mapping=True)
                if s.status("новая версия сохраняется при выключенном флаге", saved, 200):
                    rows = journal()
                    s.eq("журнал и дерево используют ту же площадку",
                         [rows["batch"]["revision"], tree()[f"album:{aid}"]["excel_history"]["concrete_fact"]],
                         [4, 28])
        finally:
            s.status("флаг активности тестовой площадки восстановлен",
                     admin.patch(f"/api/sites/{site}", json={"is_active": True}), 200)


if __name__ == "__main__":
    sys.exit(run(Suite("s28_excel_history", "История бетона и арматуры из Excel"), body))
