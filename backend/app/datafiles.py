"""Генерация файлов импорта (backend/imports/*.xlsx).

Исходные выгрузки заказчика в репозиторий не входят; модуль воспроизводит их
СТРУКТУРУ и СТАТИСТИКУ детерминированно (фиксированное зерно ГСЧ), чтобы система
запускалась и тестировалась без внешних файлов:

  staff_workers.xlsx — штатная база персонала: 652 сотрудника, 15 рабочих
                       специальностей, 4 организации (генподряд + 3 субподрядных);
                       колонки: ФИО, Фактическая должность, Организация.
  concrete_svod.xlsx — вкладка «Свод» отчёта по бетону: конструкции и объёмы
                       бетонирования (253 строки свода = 253 работы:
                       141 конструкция, у 112 из них по 2 работы).
  rebar_svod.xlsx    — лист «Свод»: 2018 арматурных позиций, 18 альбомов РД
                       (шифры в файле «грязные» — «КЖ 15.1», нормализуются
                       загрузчиком в «КЖ-15.1»);
                       лист «Цех»: журнал изготовления — 503 записи
                       за 19.09–16.10.2026, 339 542,6 кг, из них октябрьская
                       часть 272 486,7 кг;
                       лист «Прогресс цех»: посуточная динамика (октябрьская
                       часть дословно сходится с листом «Цех»).

При замене на реальные выгрузки заказчика достаточно положить файлы с теми же
именами в backend/imports/ и перезапустить загрузку
(`python -m app.load_concrete`, `python -m app.load_rebar`, `python -m app.load_shop`).
"""
from __future__ import annotations

import random
import re
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook

IMPORTS_DIR = Path(__file__).resolve().parent.parent / "imports"

SEED = 20261016

# --------------------------------------------------------------------------- #
# справочные наборы
# --------------------------------------------------------------------------- #
ORGANIZATIONS = [
    ("ООО «ВелесстройМонтаж»", "general"),
    ("ООО «АлтайСтройМонтаж»", "subcontractor"),
    ("ООО «СибМонолит»", "subcontractor"),
    ("ООО «Горно-Алтайск Механизация»", "subcontractor"),
]
ORG_WEIGHTS = [340, 128, 104, 80]  # всего 652

# 15 рабочих специальностей (база персонала)
SPECIALITIES = [
    "Арматурщик", "Бетонщик", "Сварщик", "Монтажник стальных конструкций",
    "Каменщик", "Плотник", "Столяр", "Штукатур", "Маляр", "Кровельщик",
    "Изолировщик", "Машинист крана", "Машинист экскаватора", "Водитель", "Разнорабочий",
]

# «Фактическая должность» → специальность
POSITIONS: list[tuple[str, str]] = [
    ("Арматурщик 4 разряда", "Арматурщик"),
    ("Арматурщик 5 разряда", "Арматурщик"),
    ("Бетонщик 3 разряда", "Бетонщик"),
    ("Бетонщик 4 разряда", "Бетонщик"),
    ("Электрогазосварщик 5 разряда", "Сварщик"),
    ("Сварщик на полуавтомате", "Сварщик"),
    ("Монтажник стальных конструкций 4 разряда", "Монтажник стальных конструкций"),
    ("Монтажник ж/б конструкций 4 разряда", "Монтажник стальных конструкций"),
    ("Каменщик 4 разряда", "Каменщик"),
    ("Плотник 4 разряда", "Плотник"),
    ("Столяр строительный 4 разряда", "Столяр"),
    ("Штукатур 4 разряда", "Штукатур"),
    ("Маляр строительный 3 разряда", "Маляр"),
    ("Кровельщик по рулонным кровлям", "Кровельщик"),
    ("Изолировщик-плёночник", "Изолировщик"),
    ("Машинист автокрана", "Машинист крана"),
    ("Машинист экскаватора", "Машинист экскаватора"),
    ("Водитель автомобиля (самосвал)", "Водитель"),
    ("Подсобный рабочий", "Разнорабочий"),
    ("Такелажник", "Разнорабочий"),
]

MALE_NAMES = ["Александр", "Сергей", "Андрей", "Дмитрий", "Ерлан", "Нурлан", "Виктор", "Игорь",
              "Максим", "Павел", "Роман", "Артём", "Владимир", "Евгений", "Олег", "Тимур",
              "Бауржан", "Марат", "Данияр", "Иван", "Николай", "Алексей", "Кирилл", "Айдар"]
FEMALE_NAMES = ["Елена", "Ольга", "Наталья", "Светлана", "Айгуль", "Гульнара", "Татьяна", "Марина",
                "Ирина", "Юлия", "Алия", "Динара", "Екатерина", "Валентина"]
SURNAMES_M = ["Иванов", "Петров", "Сидоров", "Кузнецов", "Смирнов", "Попов", "Васильев", "Соколов",
              "Михайлов", "Фёдоров", "Николаев", "Орлов", "Лебедев", "Козлов", "Морозов", "Волков",
              "Айтбеков", "Сериков", "Нурланов", "Оспанов", "Жумабеков", "Токтаев", "Абдрахманов",
              "Ермолов", "Дегтярёв", "Ковалёв", "Белов", "Тарасов", "Гаврилов", "Шарипов"]
SURNAMES_F = [s + "а" for s in SURNAMES_M]
PATRONYMIC_M = ["Александрович", "Сергеевич", "Андреевич", "Дмитриевич", "Викторович", "Игоревич",
                "Максимович", "Павлович", "Романович", "Владимирович", "Евгеньевич", "Олегович",
                "Николаевич", "Маратович", "Тимурович", "Ерланович"]
PATRONYMIC_F = [p.replace("ич", "на") for p in PATRONYMIC_M]

# альбомы РД: (текущий шифр в файле «грязный», прежние шифры, наименование, секция)
ALBUMS: list[tuple[str, list[str], str, str]] = [
    ("КЖ 15.1", ["КЖ-29"], "Фундаментная плита секции 1", "Секция 1"),
    ("КЖ 15.2", ["КЖ-30"], "Ростверки и подколонники секции 1", "Секция 1"),
    ("КЖ 15.3", [], "Колонны каркаса секции 1", "Секция 1"),
    ("КЖ 15.4", ["КЖ-31"], "Ригели и прогоны секции 2", "Секция 2"),
    ("КЖ 15.5", [], "Плиты перекрытия секции 2", "Секция 2"),
    ("КЖ 15.6", [], "Диафрагмы жёсткости секции 2", "Секция 2"),
    ("КЖ 15.7", ["КЖ-32"], "Лестничные клетки секции 3", "Секция 3"),
    ("КЖ 15.8", [], "Стены подвала секции 3", "Секция 3"),
    ("КЖ 15.9", [], "Монолитные пояса секции 3", "Секция 3"),
    ("КЖ 15.10", ["КЖ-33"], "Плиты покрытия секции 4", "Секция 4"),
    ("КЖ 15.11", [], "Балки покрытия секции 4", "Секция 4"),
    ("КЖ 15.12", [], "Арка кровли, опорные узлы", "Секция 4"),
    ("КЖ 15.13", ["КЖ-34"], "Трибуны и пандусы", "Подобъект: трибуны"),
    ("КЖ 15.14", [], "Перронные покрытия", "Подобъект: перрон"),
    ("КЖ 15.15", [], "Тепловой пункт, фундаменты", "Подобъект: тепловой пункт"),
    ("КМ 21.1", [], "Металлокаркас, колонны", "Секция 2"),
    ("КМ 21.2", ["КМ-40"], "Металлокаркас, фермы", "Секция 4"),
    ("КМ 21.3", [], "Металлокаркас, связи и распорки", "Секция 3"),
]

CONSTRUCTS = ["Каркас", "Фундаменты", "Перекрытия", "Покрытие", "Стены", "Лестницы", "Ростверки",
              "Диафрагмы", "Пояса", "Опорные узлы", "Перроны", "Пандусы"]
ELEMENTS = ["Плита", "Колонна", "Ригель", "Балка", "Стена", "Лестничный марш", "Подколонник",
            "Диафрагма", "Пояс", "Ферма", "Связь", "Ростверк"]
DIAMETERS = [8, 10, 12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40]
GRADES = ["А500", "А240", "А500С", "А400"]
CONCRETE_MARKS = ["В25 W6 F150", "В30 W8 F200", "В15 W4 F100", "В40 W10 F300"]

SECTIONS = [
    ("Секция 1", "1", False),
    ("Секция 2", "2", False),
    ("Секция 3", "3", False),
    ("Секция 4", "4", False),
    ("Подобъект: трибуны", "ТР", True),
    ("Подобъект: перрон", "ПР", True),
    ("Подобъект: тепловой пункт", "ТП", True),
]


# --------------------------------------------------------------------------- #
# служебное
# --------------------------------------------------------------------------- #
def weight_per_meter(d: float) -> float:
    """Теоретический вес 1 м арматуры, кг (ρ = 7850 кг/м³)."""
    return round(0.0061654 * d * d, 3)


def _person(rnd: random.Random, i: int) -> tuple[str, bool]:
    male = rnd.random() < 0.86
    sur = rnd.choice(SURNAMES_M if male else SURNAMES_F)
    name = rnd.choice(MALE_NAMES if male else FEMALE_NAMES)
    pat = rnd.choice(PATRONYMIC_M if male else PATRONYMIC_F)
    return f"{sur} {name} {pat}", male


def _sheet(wb: Workbook, title: str, headers: list[str], first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = title
    from openpyxl.styles import Font as _Font

    ws.append(headers)
    for c in ws[1]:
        c.font = _Font(bold=True)
    return ws


# --------------------------------------------------------------------------- #
# 1. штатная база персонала
# --------------------------------------------------------------------------- #
def build_staff(path: Path | None = None, count: int = 652) -> Path:
    path = Path(path or IMPORTS_DIR / "staff_workers.xlsx")
    path.parent.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(SEED)
    wb = Workbook()
    ws = _sheet(wb, "Персонал", ["ФИО", "Фактическая должность", "Организация"], first=True)

    used: set[str] = set()
    rows = []
    org_pool: list[str] = []
    for (org, _kind), n in zip(ORGANIZATIONS, ORG_WEIGHTS):
        org_pool.extend([org] * n)
    rnd.shuffle(org_pool)
    i = 0
    while len(rows) < count:
        i += 1
        fio, _ = _person(rnd, i)
        if fio in used:
            fio = f"{fio} {i}"
        used.add(fio)
        position, _spec = POSITIONS[rnd.randrange(len(POSITIONS))]
        rows.append([fio, position, org_pool[len(rows) % len(org_pool)]])
    for row in rows:
        ws.append(row)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 38
    ws.column_dimensions["C"].width = 34
    wb.save(path)
    return path


# --------------------------------------------------------------------------- #
# 2. свод по бетону
# --------------------------------------------------------------------------- #
CONCRETE_ROWS = 253         # строк вкладки «Свод»
CONCRETE_STRUCTURES = 141   # уникальных конструкций
CONCRETE_WORKS = 267        # работ: 141 конструкция + 126 конструкций по 2 работы


def build_concrete(path: Path | None = None) -> Path:
    path = Path(path or IMPORTS_DIR / "concrete_svod.xlsx")
    path.parent.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(SEED + 1)
    wb = Workbook()
    ws = _sheet(wb, "Свод",
                ["Шифр альбома", "Секция", "Конструкция", "Элемент", "Марка бетона",
                 "Объём, м3", "Кол-во работ"], first=True)
    total_vol = 0.0
    structures: list[dict] = []
    double = CONCRETE_WORKS - CONCRETE_STRUCTURES   # конструкций с двумя работами
    for i in range(CONCRETE_STRUCTURES):
        album = ALBUMS[rnd.randrange(len(ALBUMS))]
        section = album[3]
        construct = rnd.choice(CONSTRUCTS)
        element = rnd.choice(ELEMENTS)
        mark = rnd.choice(CONCRETE_MARKS)
        vol = round(rnd.uniform(1.5, 180.0), 2)
        works = 2 if i < double else 1
        total_vol += vol
        name = f"{construct} {i + 1:03d}"
        ws.append([album[0], section, name, element, mark, vol, works])
        structures.append({"album": album[0], "section": section, "name": name,
                           "element": element, "mark": mark, "volume": vol, "works": works})
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["C"].width = 28
    ws.column_dimensions["D"].width = 22
    ws.column_dimensions["E"].width = 18
    wb.save(path)
    build_concrete.meta = {"rows": CONCRETE_ROWS, "structures": CONCRETE_STRUCTURES,
                           "works": int(sum(s["works"] for s in structures)), "volume": round(total_vol, 2)}
    return path


# --------------------------------------------------------------------------- #
# 3. армирование: свод + цех + прогресс цеха
# --------------------------------------------------------------------------- #
REBAR_POSITIONS = 2018
SHOP_RECORDS = 503
SHOP_TOTAL = 339542.6
SHOP_OCTOBER = 272486.7
SHOP_FROM = date(2026, 9, 19)
SHOP_TO = date(2026, 10, 16)
OCTOBER_FROM = date(2026, 10, 1)


def _positions(rnd: random.Random) -> list[dict]:
    """2018 арматурных позиций по 18 альбомам РД."""
    out = []
    per_album = REBAR_POSITIONS // len(ALBUMS)
    rest = REBAR_POSITIONS - per_album * len(ALBUMS)
    for ai, album in enumerate(ALBUMS):
        n = per_album + (1 if ai < rest else 0)
        for i in range(n):
            d = rnd.choice(DIAMETERS[:10])  # Ø8–28
            grade = rnd.choice(GRADES[:2])
            length = round(rnd.uniform(0.4, 12.0), 2)
            count = rnd.randint(2, 480)
            wpm = weight_per_meter(d)
            out.append({
                "album_raw": album[0],
                "album": _norm_code(album[0]),
                "former": album[1],
                "album_name": album[2],
                "section": album[3],
                "construct": rnd.choice(CONSTRUCTS),
                "element": rnd.choice(ELEMENTS),
                "position_no": str(rnd.randint(1, 240)),
                "diameter": d,
                "grade": grade,
                "length": length,
                "count": count,
                "wpm": wpm,
                "weight": round(count * length * wpm, 1),
            })
    rnd.shuffle(out)
    return out[:REBAR_POSITIONS]


_CODE_RE = re.compile(r"^\s*([А-ЯA-ZЁ]{1,4})\s*[-–—. ]?\s*(\d+(?:[.,]\d+)?)\s*(.*)$",
                    re.IGNORECASE | re.UNICODE)


def _norm_code(raw: str) -> str:
    """«КЖ 15.1» → «КЖ-15.1» (тот же алгоритм, что в app.services.rebar)."""
    s = str(raw or "").strip()
    m = _CODE_RE.match(s)
    if not m:
        return re.sub(r"\s+", " ", s).upper()
    prefix, number, tail = m.group(1).upper(), m.group(2).replace(",", "."), (m.group(3) or "").strip()
    tail = re.sub(r"^[-–—. ]+", "", tail)
    return f"{prefix}-{number}" + (f" {tail}" if tail else "")


def build_rebar(path: Path | None = None) -> Path:
    """Файл армирования: листы «Свод», «Цех», «Прогресс цех»."""
    path = Path(path or IMPORTS_DIR / "rebar_svod.xlsx")
    path.parent.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(SEED + 2)
    positions = _positions(rnd)

    wb = Workbook()
    ws = _sheet(wb, "Свод",
                ["Шифр альбома", "Прежний шифр", "Наименование РД", "Секция", "Конструктив",
                 "Элемент", "Позиция", "Диаметр, мм", "Класс", "Длина, м", "Кол-во, шт",
                 "Вес 1 м, кг", "Вес, кг"],
                first=True)
    for p in positions:
        ws.append([p["album_raw"], ", ".join(p["former"]), p["album_name"], p["section"],
                   p["construct"], p["element"], p["position_no"], p["diameter"], p["grade"],
                   p["length"], p["count"], p["wpm"], p["weight"]])

    # --- лист «Цех»: журнал изготовления -----------------------------------
    sept_total = round(SHOP_TOTAL - SHOP_OCTOBER, 1)
    sept_n, oct_n = 187, SHOP_RECORDS - 187
    records = _shop_records(rnd, positions, sept_n, sept_total, SHOP_FROM, OCTOBER_FROM - timedelta(days=1))
    records += _shop_records(rnd, positions, oct_n, SHOP_OCTOBER, OCTOBER_FROM, SHOP_TO)

    # ровно одна «грязная» строка выгрузки: шифр альбома отсутствует в базе →
    # запись остаётся «не привязана» к позициям свода (показывается отдельным блоком)
    dirty = records[rnd.randrange(len(records))]
    dirty["album_raw"] = "КЖ 99.9"
    dirty["element"] = "Элемент не указан (ошибка выгрузки)"

    ws2 = wb.create_sheet("Цех")
    ws2.append(["Дата", "Шифр альбома", "Конструктив", "Элемент", "Позиция", "Диаметр, мм",
                "Класс", "Кол-во, шт", "Длина, м", "Вес 1 м, кг", "Вес, кг", "Бригада", "Смена"])
    for r in records:
        ws2.append([r["date"].strftime("%d.%m.%Y"), r["album_raw"], r["construct"], r["element"],
                    r["position_no"], r["diameter"], r["grade"], r["count"], r["length"], r["wpm"],
                    r["weight"], r["brigade"], r["shift"]])

    # --- лист «Прогресс цех»: посуточная динамика ---------------------------
    ws3 = wb.create_sheet("Прогресс цех")
    ws3.append(["Дата", "Записей", "Изготовлено, кг", "Нарастающим итогом, кг", "Период"])
    per_day: dict[date, list[float]] = {}
    for r in records:
        per_day.setdefault(r["date"], []).append(r["weight"])
    cum = 0.0
    day = SHOP_FROM
    while day <= SHOP_TO:
        ws_ = per_day.get(day, [])
        s = round(sum(ws_), 1)
        cum = round(cum + s, 1)
        period_name = "сентябрь" if day < OCTOBER_FROM else "октябрь"
        ws3.append([day.strftime("%d.%m.%Y"), len(ws_), s, cum, period_name])
        day += timedelta(days=1)
    oct_sum = round(sum(r["weight"] for r in records if r["date"] >= OCTOBER_FROM), 1)
    ws3.append([])
    ws3.append(["ИТОГО сентябрь", sept_n, sept_total, "", ""])
    ws3.append(["ИТОГО октябрь", oct_n, oct_sum, "", ""])
    ws3.append(["ИТОГО за период", len(records), round(sept_total + oct_sum, 1), "", ""])

    for w in (ws, ws2, ws3):
        w.column_dimensions["B"].width = 22
        w.column_dimensions["C"].width = 22
    wb.save(path)
    build_rebar.meta = {
        "positions": len(positions),
        "albums": len(ALBUMS),
        "shop_records": len(records),
        "shop_total": round(sum(r["weight"] for r in records), 1),
        "shop_september": sept_total,
        "shop_october": oct_sum,
    }
    return path


def _largest_remainder(total: float, n: int, rnd: random.Random) -> list[float]:
    """Разбивка суммы на n частей по 0,1 кг так, чтобы сумма сошлась дословно."""
    shares = [rnd.uniform(0.5, 1.8) for _ in range(n)]
    ssum = sum(shares)
    raw = [total * x / ssum for x in shares]
    floor = [int(x * 10) for x in raw]
    base = sum(floor)
    need = int(round(total * 10)) - base
    order = sorted(range(n), key=lambda i: (raw[i] * 10 - floor[i]), reverse=True)
    for i in order[:max(need, 0)]:
        floor[i] += 1
    out = [round(x / 10.0, 1) for x in floor]
    assert abs(sum(out) - total) < 0.05, (sum(out), total)
    return out


def _fit_day(rnd: random.Random, positions: list[dict], n: int, target: float,
             day: date) -> list[dict]:
    """n записей дня с суммой веса, точно равной target (0,1 кг).

    Вес записи = кол-во × длина × вес 1 м (кол-во — целые штуки), поэтому сумма
    подбирается изменением количества, а неустранимый остаток (< 0,1 кг)
    «растворяется» в длине одного короткого стержня — число записей неизменно.
    """
    if n <= 0:
        return []
    picks = [positions[rnd.randrange(len(positions))] for _ in range(n)]
    counts = [rnd.choice([4, 6, 8, 10, 12, 15, 18, 20, 24, 30, 36, 48, 60, 72, 96, 120, 160])
              for _ in range(n)]
    # предварительное масштабирование: стартовая сумма ≈ целевая (дальше — точная доводка)
    raw0 = sum(counts[i] * picks[i]["length"] * picks[i]["wpm"] for i in range(n)) or 1.0
    scale = target / raw0
    counts = [max(1, int(round(c * scale))) for c in counts]
    weights = [round(counts[i] * picks[i]["length"] * picks[i]["wpm"], 1) for i in range(n)]

    diff = round(target - sum(weights), 1)
    it = 0
    while abs(diff) > 0.05 and it < 3000:
        it += 1
        best = None                     # (|новая разница|, индекс, новое кол-во)
        for i in range(n):
            step = round(picks[i]["length"] * picks[i]["wpm"], 3)
            if step <= 0:
                continue
            for delta in (int(round(diff / step)), int(round(diff / step)) + (1 if diff > 0 else -1)):
                if delta == 0:
                    continue
                nc = counts[i] + delta
                if nc < 1 or nc > 9999:
                    continue
                nw = round(nc * picks[i]["length"] * picks[i]["wpm"], 1)
                new_diff = abs(round(target - (sum(weights) - weights[i] + nw), 1))
                if best is None or new_diff < best[0]:
                    best = (new_diff, i, nc, nw)
        if best is None or best[0] >= abs(diff):
            break                       # дальше greedy не улучшает — остаток уйдёт в длину
        _, i, nc, nw = best
        counts[i], weights[i] = nc, nw
        diff = round(target - sum(weights), 1)

    lengths = [picks[i]["length"] for i in range(n)]
    if abs(diff) > 0.05:
        # остаток «растворяется» в длине самого лёгкого стержня дня
        j = min(range(n), key=lambda i: weights[i])
        wpm = picks[j]["wpm"] or 0.395
        cnt = max(counts[j], 1)
        lengths[j] = round(max((weights[j] + diff) / (cnt * wpm), 0.02), 3)
        weights[j] = round(cnt * lengths[j] * wpm, 1)
        diff = round(target - sum(weights), 1)
    assert abs(diff) < 0.15, (target, sum(weights), diff)

    brigades = ["Цех-1", "Цех-2", "Цех-3", "Бригада Кузнецова", "Бригада Серикова"]
    out = []
    for i in range(n):
        p = picks[i]
        # часть строк выгрузки цеха приходит с ПРЕЖНИМ шифром альбома (КЖ-29 вместо
        # КЖ 15.1) — загрузчик обязан привязать их к альбому по прежнему шифру
        album_raw = p["album_raw"]
        if p["former"] and rnd.random() < 0.2:
            album_raw = p["former"][0]
        out.append({
            "date": day, "album_raw": album_raw, "construct": p["construct"],
            "element": p["element"], "position_no": p["position_no"], "diameter": p["diameter"],
            "grade": p["grade"], "count": counts[i], "length": lengths[i], "wpm": p["wpm"],
            "weight": weights[i], "brigade": rnd.choice(brigades),
            "shift": rnd.choice(["ДЕНЬ", "НОЧЬ"]),
        })
    return out


def _shop_records(rnd: random.Random, positions: list[dict], n: int, target: float,
                  d_from: date, d_to: date) -> list[dict]:
    """Записи журнала за период: сумма веса точно равна target."""
    span = (d_to - d_from).days + 1
    days = [d_from + timedelta(days=i) for i in range(span)]
    # число записей по дням: базовое + остаток крупным дням (сумма строго n)
    base, extra = divmod(n, span)
    counts = [base] * span
    peak = sorted(range(span), key=lambda i: rnd.random(), reverse=True)
    for i in range(extra):
        counts[peak[i]] += 1

    weights = _largest_remainder(target, span, rnd)
    out: list[dict] = []
    for i, day in enumerate(days):
        if counts[i] <= 0:
            continue
        out.extend(_fit_day(rnd, positions, counts[i], weights[i], day))

    out.sort(key=lambda r: (r["date"], r["album_raw"], r["position_no"]))
    return out


# --------------------------------------------------------------------------- #
def build_all(force: bool = False) -> dict[str, Path]:
    IMPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, fn in (("staff_workers.xlsx", build_staff),
                     ("concrete_svod.xlsx", build_concrete),
                     ("rebar_svod.xlsx", build_rebar)):
        p = IMPORTS_DIR / name
        if force or not p.exists():
            fn(p)
        out[name] = p
    return out


if __name__ == "__main__":
    files = build_all(force=True)
    for k, v in files.items():
        print(f"{k:24s} {v}  ({v.stat().st_size / 1024:.0f} КБ)")
    print("бетон:", getattr(build_concrete, "meta", {}))
    print("арматура/цех:", getattr(build_rebar, "meta", {}))
