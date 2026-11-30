"""Печать A4: HTML-версия формы «Отчёт за смену» (браузерная печать).

Визуальный облик повторяет эталонный бланк заказчика
(«отчёт Терзич Горан 19.06.26.xlsx»): двухязычные шапки колонок
(сербохорватский / русский), одна таблица смены, в которой под каждой
работой идут её детали (арматура) и привязанные материалы, справа —
список рабочих с матрицей занятости по номерам работ и примечания;
внизу — «Укупно сати за смену / Сумма часов за смену», блок техники
«2. Работа строительной техники» и подпись прораба.

Блок «Итоги под каждый вид работ» из формы исключён по требованию
заказчика.

Дублирование информации по технике исключено: колонки
«Коришћена техника / Машино-часы» убраны из таблицы смены — все данные
о технике выводятся только внизу формы (раздел «2. Работа строительной
техники»), как в эталонном бланке заказчика.

Формат вывода — печать на листе A4 (альбомная ориентация): ширины
колонок подобраны так, чтобы форма умещалась на один лист без переноса
на вторую страницу, а текст в ячейках не переносится по слогам
(no-wrap + ellipsis) — части слов внутри одной ячейки не обрываются.
"""
from __future__ import annotations

from datetime import date as _date
from html import escape

from ..models import ShiftReport

SHIFT_TITLE = {"day": "ДЕНЬ · ДАН", "night": "НОЧЬ · НОЋ"}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря"]
STATUS = {"draft": "черновик", "submitted": "отправлен",
          "verified": "проверен", "returned": "возвращён"}

CSS = """
/* Печать на листе A4, альбомная ориентация (landscape) */
@page { size: A4 landscape; margin: 7mm; }
* { box-sizing: border-box; }
html, body { width: 100%; }
body { font-family: Arial, "DejaVu Sans", sans-serif; font-size: 8pt; color: #111; margin: 0;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; }
/* шапка как в эталонном бланке: логотип сверху слева, заголовок справа */
.headband { display: flex; align-items: center; gap: 12px; margin-bottom: 6px; }
.headband img.logo { height: 44px; width: auto; flex: 0 0 auto; }
.headband .htext { flex: 1; text-align: center; }
h1 { font-size: 11pt; margin: 0 0 2px; text-align: center; letter-spacing: .3px;
     text-transform: uppercase; }
.sub { text-align: center; color: #555; font-size: 7pt; margin-bottom: 6px; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; }
th, td { border: .5pt solid #9aa7b4; padding: 1px 3px; vertical-align: middle;
         /* запрет переноса: слово целиком умещается в ячейку — иначе сжимается
            масштаб шрифта (частичные переносы слов внутри ячеек исключены) */
         white-space: nowrap; overflow: hidden; }
.fit { transform: scale(var(--fit, 1)); transform-origin: left center;
       display: inline-block; max-width: calc(100% / var(--fit, 1)); }
th { background: #1f3b57; color: #fff; font-size: 6.5pt; text-align: center; font-weight: 600;
     line-height: 1.12; }
th .hr { display: block; opacity: .75; font-weight: 400; font-style: italic; }
td.n { text-align: right; } td.c { text-align: center; }
.hdr { table-layout: auto; }
.hdr td { background: #dce6f1; font-weight: 700; }
.hdr td.v { background: #fff; font-weight: 400; }
.hdr td.mark { background: #fff; text-align: center; font-size: 9pt; letter-spacing: 1px; }
tr.total td { background: #dce6f1; font-weight: 700; }
tr.sum td { background: #dce6f1; font-weight: 700; font-size: 9pt; text-align: center; }
tr.detail td { font-size: 7pt; color: #333; background: #fbfcfe; }
tr.material td { font-size: 7pt; color: #1a4a1a; background: #f2f9f2; }
tr.material td.name::before { content: "▪ "; }
tr.hidden td.name { background: #fff2cc; }
.workname { font-weight: 700; }
.small { font-size: 7pt; color: #555; }
/* техника — только внизу формы (дублирование по технике исключено) */
.machinery { margin-top: 6px; }
.machinery h2 { font-size: 9pt; margin: 0 0 3px; }
.machinery table { table-layout: auto; }
.machinery td, .machinery th { font-size: 7.5pt; }
.sign { margin-top: 10px; display: flex; gap: 24px; }
.sign div { flex: 1; }
.line { border-bottom: .5pt solid #111; height: 16px; margin-bottom: 2px; }
.warn { background: #fff2cc; padding: 3px 6px; border: .5pt solid #d6b656; margin-top: 6px; }
.toolbar { margin: 0 0 8px; text-align: right; }
.toolbar button { font: inherit; padding: 4px 10px; cursor: pointer; }
@media print { .toolbar { display: none; } }
"""


def _ru_date(d) -> str:
    if isinstance(d, str):
        return d
    return f"«{d.day:02d}» {MONTHS[d.month - 1]} {d.year} г."


def _f(v, digits=1):
    if v is None or v == "":
        return "—"
    try:
        return f"{float(v):,.{digits}f}".replace(",", " ")
    except (TypeError, ValueError):
        return str(v)


def weather_line(report) -> str:
    """Погода смены: осадки + температура и ветер в зависимости от времени
    смены (день/ночь) и даты смены — значения сохраняются по часам смены."""
    parts = [report.weather or "—"]
    tmin, tmax = report.temperature_min, report.temperature_max
    if tmin is not None or tmax is not None:
        if tmin is not None and tmax is not None and abs(float(tmax) - float(tmin)) < 0.05:
            parts.append(f"{_f(tmin)} °C")
        else:
            parts.append(f"{_f(tmin)}…{_f(tmax)} °C")
    if report.wind is not None:
        parts.append(f"ветер {_f(report.wind)} км/ч")
    return ", ".join(parts)


def _bi(main: str, ru: str) -> str:
    """Двухязычная шапка колонки — как в эталонном бланке заказчика."""
    return f'{main}<span class="hr">{ru}</span>' if ru else main


def _logo_tag() -> str:
    """Логотип из эталонного бланка — сверху слева, как в образце."""
    try:
        from .shift_xlsx import LOGO_B64
    except Exception:  # pragma: no cover
        LOGO_B64 = ""
    if not LOGO_B64:
        return ""
    return f'<img class="logo" alt="logo" src="data:image/png;base64,{LOGO_B64}"/>'


# --------------------------------------------------------------------------- #
# Форматирование под печать A4 (landscape): подбор ширины колонок и размера
# текста так, чтобы слово целиком умещалось в ячейку (перенос частей слов
# внутри одной ячейки исключён).
# --------------------------------------------------------------------------- #
_CHAR_W = 0.52      # средняя ширина символа Arial, em (для строчных букв)
_MIN_COL_CM = 1.1   # минимальная ширина колонки с учётом полей ячейки
_MAX_TEXT_EM = 7.4  # максимальная «ширина» строки текста в em до сжатия шрифта
_PAGE_CM = 27.7     # рабочая область A4 landscape (29.7 см − поля 2×1 см)


def _text_w(s, pt=8.0) -> float:
    """Приблизительная ширина строки в см при кегле pt (без переноса)."""
    return len(str(s)) * _CHAR_W * pt / 28.35


def _cell(text, pt=8.0, cls="", style="") -> str:
    """Ячейка: если слово не влезает в типовую ширину — текст сжимается
    (transform: scale), а не переносится по слогам."""
    fit = min(1.0, _MAX_TEXT_EM * pt / 28.35 / max(_text_w(text, pt), 0.01))
    inner = text if fit >= 0.999 else f'<span class="fit" style="--fit:{fit:.2f}">{text}</span>'
    a = f' class="{cls}"' if cls else ""
    st = f' style="{style}"' if style else ""
    return f"<td{a}{st}>{inner}</td>"


def render_shift_report(d: dict, report: ShiftReport) -> str:
    items = d["work_items"]
    matrix: dict[int, dict[int, float]] = {}
    worker_info: dict[int, dict] = {}
    for it in items:
        for w in it["workers"]:
            matrix.setdefault(w["worker_id"], {})[it["no"]] = float(w["hours"] or 0)
            worker_info[w["worker_id"]] = {"name": w["full_name"], "spec": w.get("speciality") or ""}
    # рабочие переклички тоже попадают в «Списак радника» (как в эталоне)
    for rc in d["rollcall"]:
        if rc["present"]:
            worker_info.setdefault(rc["worker_id"],
                                   {"name": rc["full_name"], "spec": rc.get("speciality") or ""})
            matrix.setdefault(rc["worker_id"], {})
            if not matrix[rc["worker_id"]]:
                matrix[rc["worker_id"]][0] = 0.0   # заглушка, строка без часов

    def scope_label(row):
        scope = row.get("construction")
        return f' · {scope["designation"]} · {scope["name"]}' if scope else ""

    materials_by_work: dict[int, list[dict]] = {}
    loose_materials: list[dict] = []
    for m in d.get("material_items") or []:
        if m.get("work_item_id"):
            materials_by_work.setdefault(m["work_item_id"], []).append(m)
        else:
            loose_materials.append(m)

    contractor = (report.foreman.organization.name if report.foreman and report.foreman.organization
                  else (report.site.name if report.site else "—"))
    object_name = report.site.name if report.site else ""
    parts: list[str] = []
    parts.append(f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>Извештај о пословима · Отчёт за смену · {_ru_date(report.report_date)}</title>
<style>{CSS}</style></head><body>
<div class="toolbar"><button onclick="window.print()">Печать (A4)</button></div>
<div class="headband">{_logo_tag()}
<div class="htext">
<h1>Отчёт за смену — Извештај о обављеним пословима за смјену
· Отчёт о выполненных работах за смену</h1>
<div class="sub">ВЕЛЕССТРОЈМОНТАЖ · ВЕЛЕССТРОЙМОНТАЖ — система учёта строительных работ</div>
</div></div>
<table class="hdr">
<tr><td style="width:17%">Објекат<span class="hr">Объект</span></td><td class="v" style="width:33%">{object_name}</td>
    <td style="width:17%">Означити<span class="hr">Обозначить</span></td>
    <td class="v mark">{'☑ ДАН / ДЕНЬ' if report.shift == 'day' else '☐ ДАН / ДЕНЬ'}&nbsp;&nbsp;{'☑ НОЋ / НОЧЬ' if report.shift == 'night' else '☐ НОЋ / НОЧЬ'}</td></tr>
<tr><td>Име и презиме пословође (мастера)<span class="hr">Ф.И.О. прораба (мастера)</span></td>
    <td class="v">{report.foreman.full_name if report.foreman else ''}</td>
    <td>Шифра пословође (мастера)<span class="hr">Шифр прораба (мастера)</span></td>
    <td class="v">{(report.foreman.code if report.foreman else '') or '—'}</td></tr>
<tr><td>Датум смјене<span class="hr">Дата смены</span></td><td class="v">{_ru_date(report.report_date)}</td>
    <td>Подрядчик / Статус</td>
    <td class="v">{contractor} · {STATUS.get(report.status, report.status)}</td></tr>
<tr><td>Време<span class="hr">Погода</span></td><td class="v">{weather_line(report)}</td>
    <td>Послат<span class="hr">Отправлен</span></td>
    <td class="v">{report.submitted_at.strftime('%d.%m.%Y %H:%M') if report.submitted_at else 'черновик'}</td></tr>
</table>""")

    # ------------------------------------------------------------------ #
    # единая таблица смены (как в эталоне): работы + детали + материалы,
    # справа — список рабочих, матрица занятости и примечания.
    # Колонки техники из этой таблицы ИСКЛЮЧЕНЫ: данные о технике
    # выводятся только один раз — в блоке внизу формы («2. Работа
    # строительной техники»), дублирование устранено.
    # ------------------------------------------------------------------ #
    n_workers = max(len(worker_info), 1)
    body_rows = (sum(1 + len(it["rebar_items"] or []) + len(materials_by_work.get(it["id"], []))
                     + (1 if it["deviation_reason"] else 0) for it in items)
                 + (1 if loose_materials else 0))
    nrows = max(body_rows, n_workers, 1)

    # ---------------- ширины колонок под лист A4 (landscape) ------------- #
    def longest_word(texts) -> str:
        """Самое длинное слово среди строк — ориентир ширины ячейки, чтобы
        перенос частей слов внутри одной ячейки был исключён."""
        words = [w for t in texts if t for w in str(t).split()]
        return max(words, key=len, default="")

    w_no = max(_MIN_COL_CM, _text_w("№ позиции", 6.5))
    w_unit = max(0.9, _text_w(longest_word(it["unit"] or "" for it in items) or "кг", 8) + .2)
    w_vol = max(1.0, _text_w(max((_f(it["volume"], 2) for it in items), key=len, default="0"), 8) + .2)
    w_hrs = max(1.0, _text_w(max((_f(it["hours"]) for it in items), key=len, default="0"), 8) + .2)
    w_r = max(0.7, _text_w(str(n_workers), 8) + .3)
    w_tot = max(_MIN_COL_CM, _text_w("К-во часов", 6.5))
    w_matrix = max(0.7, min(_MIN_COL_CM,
                            _text_w(max((_f(v) for it in items for w in it["workers"]
                                         if (v := w["hours"])), key=len, default="0"), 8) + .2))
    w_worker = min(6.2, max(2.6, _text_w(longest_word(info["name"] for info in worker_info.values())
                                         or "Рабочий", 8) + .2))
    w_spec = min(4.6, max(2.0, _text_w(longest_word(info["spec"] for info in worker_info.values())
                                       or "Специальность", 7) + .2))
    note_texts = [*(m.get("note") or "" for m in (d["machinery_items"] or [])),
                  *(ri["label"] for it in items for ri in (it["rebar_items"] or []))]
    w_note = min(5.2, max(2.2, _text_w(longest_word(note_texts) or "Примечание", 7) + .2))
    # колонка работ: ширина самого длинного слова в наименованиях
    w_work_min = max(2.4, _text_w(longest_word(f'{it["work_type"] or ""} {it["work_place"] or ""}'
                                               for it in items) or "Работа", 8) + .2)
    fixed_cm = w_no + w_unit + w_vol + w_hrs + w_r + w_tot + w_worker + w_spec + w_note \
        + w_matrix * len(items)
    w_work = max(w_work_min, _PAGE_CM - fixed_cm)
    total_cm = fixed_cm + w_work
    if total_cm > _PAGE_CM:      # не влезает даже по минимуму — равномерно сжимаем
        scale = _PAGE_CM / total_cm
        w_work, w_worker, w_spec, w_note = (w * scale for w in (w_work, w_worker, w_spec, w_note))
        w_matrix = max(0.5, w_matrix * scale)
        total_cm = (fixed_cm - w_matrix * len(items)) + w_matrix * len(items) \
            + w_work + w_worker + w_spec + w_note

    def pct(cm: float) -> str:
        return f"{cm / total_cm * 100:.2f}%"

    parts.append('<table><thead><tr>'
                 f'<th style="width:{pct(w_no)}">{_bi("№ поз. дог.", "№ позиции")}</th>'
                 f'<th style="width:{pct(w_work)}">Наименование строительных работ, оси, отметки</th>'
                 f'<th style="width:{pct(w_unit)}">{_bi("Јединица", "Ед. изм.")}</th>'
                 f'<th style="width:{pct(w_vol)}">{_bi("Укупно урађено", "Итого выполнено")}</th>'
                 f'<th style="width:{pct(w_hrs)}">{_bi("Отраб. часы", "за смену")}</th>'
                 f'<th style="width:{pct(w_r)}">{_bi("Р.", "№")}</th>'
                 f'<th style="width:{pct(w_worker)}">{_bi("Списак радника", "Список рабочих")}</th>')
    for i in range(1, len(items) + 1):
        parts.append(f'<th style="width:{pct(w_matrix)}">{i}</th>')
    parts.append(f'<th style="width:{pct(w_tot)}">{_bi("К-во отработанных часов", "")}</th>'
                 f'<th style="width:{pct(w_spec)}">{_bi("Специальность рабочих", "")}</th>'
                 f'<th style="width:{pct(w_note)}">{_bi("Коментари", "Примечания")}</th>')
    parts.append("</tr></thead><tbody>")

    work_by_id = {it["id"]: it for it in items}
    workers_sorted = sorted(worker_info.items(), key=lambda kv: kv[1]["name"])
    for ridx in range(nrows):
        cells: list[str] = []
        # левая часть — работы / детали / материалы
        if ridx < len(items):
            it = items[ridx]
            cls = ' class="hidden"' if it["is_hidden"] else ""
            place = f' <span class="small">({escape(it["work_place"] + scope_label(it))})</span>' if it["work_place"] else ""
            hidden_mark = " · скрытые работы" if it["is_hidden"] else ""
            cells.append(f'<td class="c"{cls}>{it["no"]}.</td>'
                         f'<td class="name"{cls}><span class="workname">{escape(it["work_type"] or "")}</span>'
                         f'{place}{hidden_mark}</td>'
                         f'<td class="c">{it["unit"] or ""}</td>'
                         f'<td class="n">{_f(it["volume"], 2)}</td>'
                         f'<td class="n">{_f(it["hours"])}</td>')
        elif ridx < len(items) + len(loose_materials):
            m = loose_materials[ridx - len(items)]
            label = f'{m["material"] or m.get("material_type") or "Материал"} — {_f(m["quantity"], 3)} {m["unit"] or ""}'
            cells.append('<td class="c"></td>'
                         f'<td class="name material-line">Материал (без привязки): {escape(label + scope_label(m))}</td>'
                         '<td></td><td></td><td></td>')
        else:
            cells.append('<td></td><td></td><td></td><td></td><td></td>')

        # правая часть — список рабочих + матрица занятости + примечания
        if ridx < len(workers_sorted):
            wid, info = workers_sorted[ridx]
            per_work = {k: v for k, v in matrix.get(wid, {}).items() if k}
            total = sum(per_work.values())
            cells.append(f'<td class="c">{ridx + 1}</td><td>{info["name"]}</td>')
            for i in range(1, len(items) + 1):
                v = per_work.get(i)
                cells.append(f'<td class="c">{_f(v) if v else ""}</td>')
            cells.append(f'<td class="c"><b>{_f(total) if total else ""}</b></td>'
                         f'<td class="small">{info["spec"]}</td>'
                         '<td></td>')
        else:
            cells.append('<td></td><td></td>' + '<td></td>' * len(items)
                         + '<td></td><td></td><td></td>')
        parts.append("<tr>" + "".join(cells) + "</tr>")

        # строки-детали текущей работы: арматура и привязанные материалы
        if ridx < len(items):
            it = items[ridx]
            detail_cols = 7 + len(items) + 3
            for k, ri in enumerate(it["rebar_items"] or [], start=1):
                parts.append(f'<tr class="detail"><td class="c">{it["no"]}.{k}</td>'
                             f'<td colspan="{detail_cols - 1}">{ri["label"]}</td></tr>')
            for m in materials_by_work.get(it["id"], []):
                label = f'{m["material"] or m.get("material_type") or "Материал"} — ' \
                        f'{_f(m["quantity"], 3)} {m["unit"] or ""}'
                note = f' <span class="small">{escape(m["note"])}</span>' if m.get("note") else ""
                parts.append(f'<tr class="material"><td class="c">м.{it["no"]}</td>'
                             f'<td class="name" colspan="{detail_cols - 1}">{escape(label + scope_label(m))}{note}</td></tr>')
            if it["deviation_reason"]:
                parts.append(f'<tr class="detail"><td></td><td colspan="{detail_cols - 1}">'
                             f'<b>Причина отклонения:</b> {it["deviation_reason"]}</td></tr>')

    # итого по колонкам матрицы (часы по работам)
    col_totals = []
    grand = 0.0
    for i in range(1, len(items) + 1):
        s = sum(v.get(i, 0.0) for v in matrix.values())
        grand += s
        col_totals.append(_f(s) if s else "")
    parts.append('<tr class="total"><td></td><td colspan="4">Итого часов по работам</td>'
                 '<td></td><td></td>'
                 + "".join(f'<td class="c">{v}</td>' for v in col_totals)
                 + f'<td class="c">{_f(grand)}</td><td colspan="2"></td></tr>')
    # «Итоги под каждый вид работ» из формы исключены: объём и часы уже
    # показаны в строке каждой работы, материалы — под своей работой.
    parts.append("</tbody></table>")

    # ------------------------------------- техника — только внизу формы -- #
    # (дублирование информации по технике исключено: единственное место
    #  вывода данных о машинах — этот блок, как в эталонном бланке)
    m_items = d["machinery_items"] or []
    mp = ['<div class="machinery"><h2>2. Работа строительной техники '
          '(Коришћена техника · Использованная техника)</h2>',
          '<table><thead><tr>'
          + _bi("№", "") + '</th><th>Тип техники<span class="hr">Вид машины</span></th>'
          '<th>Марка / модель</th><th>Гос. номер<span class="hr">Рег. знак</span></th>'
          '<th>Машино-часы<span class="hr">К-во часова у техници</span></th>'
          '<th>Простой, ч</th><th>Причина простоя / водитель<span class="hr">Коментари</span></th>'
          '</tr></thead><tbody>']
    if not m_items:
        mp.append('<tr><td class="c">—</td><td colspan="6">Техника в смену не задействована</td></tr>')
    for i, m in enumerate(m_items, start=1):
        model = m["model"] or "—"
        plate = m["plate_number"] or "—"
        note_bits = [b for b in [m["idle_reason"] and f'простой {_f(m["hours_idle"])} ч: {m["idle_reason"]}',
                                 m.get("driver"), m.get("note")] if b]
        mp.append(f'<tr><td class="c">{i}</td><td>{m["type"] or "—"}</td>'
                  f'<td>{model}</td><td class="c">{plate}</td>'
                  f'<td class="n">{_f(m["hours_work"])}</td>'
                  f'<td class="n">{_f(m["hours_idle"]) if m["hours_idle"] else "—"}</td>'
                  f'<td class="small">{"; ".join(note_bits) or "—"}</td></tr>')
    if m_items:
        mp.append(f'<tr class="total"><td></td><td colspan="3">ИТОГО машино-часов</td>'
                  f'<td class="n">{_f(t_mh := sum(float(m["hours_work"] or 0) for m in m_items))}</td>'
                  f'<td class="n">{_f(sum(float(m["hours_idle"] or 0) for m in m_items))}</td>'
                  f'<td></td></tr>')
    mp.append("</tbody></table></div>")
    parts.append("".join(mp))

    # ---------------------------------------------- сумма часов и подписи
    t = d["totals"]
    total_shift_hours = max(t["work_hours"], t["timesheet_hours"], t["matrix_hours"])
    n_tbl_cols = 10 + len(items)   # колонок в таблице смены (для точного colspan)
    parts.append(f'<table><tr class="sum">'
                 f'<td style="width:34%">Укупно сати за смену / '
                 f'Сумма часов за смену · СУММА ЧАСОВ ЗА СМЕНУ</td>'
                 f'<td class="c">{_f(t["work_hours"])}</td>'
                 + "".join('<td></td>' for _ in range(len(items)))
                 + f'<td class="c">{_f(max(t["matrix_hours"], t["timesheet_hours"]))}</td>'
                 f'<td class="c" colspan="{n_tbl_cols - 8 - len(items)}">{_f(total_shift_hours)} ч</td></tr>'
                 f'<tr><td class="small" colspan="2">Работы — {_f(t["work_hours"])} ч; '
                 f'табель (по карнету) — {_f(t["timesheet_hours"])} ч; матрица занятости — '
                 f'{_f(t["matrix_hours"])} ч; явка {t["brigade_present"]} из {t["brigade_total"]} чел.</td>'
                 f'<td colspan="{n_tbl_cols - 2}" class="small">Техника — '
                 f'{_f(t["machinery_hours"])} маш.-ч; простой {_f(t["idle_hours"])} ч '
                 f'(подробно — раздел «2. Работа строительной техники»)</td>'
                 f'</tr></table>')
    sig = report.signature or {}
    office = report.office_signature or {}
    parts.append(f"""<div class="sign">
<div><div class="line"></div><div class="small">Потпис пословође (мастера) · Подпись Прораба (мастера):
{report.foreman.full_name if report.foreman else ''}
(шифр {(report.foreman.code if report.foreman else '') or '—'})
{'· подписано ' + sig['signed_at'][:16].replace('T', ' ') if sig else '· не подписан'}</div></div>
<div><div class="line"></div><div class="small">Начальник участка (офис):
{'· ознакомлен ' + office['signed_at'][:16].replace('T', ' ') if office else '—'}</div></div>
</div>""")
    if report.return_reason:
        parts.append(f'<div class="warn"><b>Замечания офиса (возврат №{report.return_count}):</b> '
                     f'{report.return_reason}</div>')
    if not report.signature:
        parts.append('<div class="warn">Отчёт не подписан — печать носит предварительный характер.</div>')
    parts.append(f'<p class="small">Дедлайн отправки: {d["deadline"]}'
                 f'{" · ОТПРАВЛЕН С ОПОЗДАНИЕМ" if d.get("late") else ""}</p>')
    parts.append("</body></html>")
    return "".join(parts)
