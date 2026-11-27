"""Печать A4: HTML-версия формы «Отчёт за смену» (браузерная печать).

Состав — тот же, что в эталонном Excel-шаблоне заказчика:
шапка (дата, подрядчик, ДЕНЬ/НОЧЬ, ФИО и шифр прораба), работы с колонкой
«№ позиции по порядку» и подпозициями-деталями, матрица занятости рабочих по
номерам работ (без ограничения в 10 колонок), итоги под каждый вид работ,
техника с гос. номером и машино-часами, сумма часов, подписи.
"""
from __future__ import annotations

from datetime import date as _date

from ..models import ShiftReport

SHIFT_TITLE = {"day": "ДЕНЬ", "night": "НОЧЬ"}
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня",
          "июля", "августа", "сентября", "октября", "ноября", "декабря"]
STATUS = {"draft": "черновик", "submitted": "отправлен",
          "verified": "проверен", "returned": "возвращён"}

CSS = """
@page { size: A4 landscape; margin: 10mm; }
* { box-sizing: border-box; }
body { font-family: Arial, "DejaVu Sans", sans-serif; font-size: 9pt; color: #111; margin: 0; }
h1 { font-size: 13pt; margin: 0 0 2px; text-align: center; letter-spacing: .3px; }
.sub { text-align: center; color: #555; font-size: 7.5pt; margin-bottom: 8px; }
table { border-collapse: collapse; width: 100%; }
th, td { border: .5pt solid #9aa7b4; padding: 2px 4px; vertical-align: top; }
th { background: #1f3b57; color: #fff; font-size: 7.5pt; text-align: center; font-weight: 600; }
td.n { text-align: right; } td.c { text-align: center; }
.hdr td { background: #dce6f1; font-weight: 700; }
.hdr td.v { background: #fff; font-weight: 400; }
h2 { font-size: 9.5pt; margin: 10px 0 4px; }
tr.total td { background: #dce6f1; font-weight: 700; }
tr.detail td { font-size: 7.5pt; color: #333; background: #fbfcfe; }
tr.hidden td.name { background: #fff2cc; }
.small { font-size: 7.5pt; color: #555; }
.sign { margin-top: 12px; display: flex; gap: 24px; }
.sign div { flex: 1; }
.line { border-bottom: .5pt solid #111; height: 18px; margin-bottom: 2px; }
.warn { background: #fff2cc; padding: 4px 6px; border: .5pt solid #d6b656; margin-top: 8px; }
.toolbar { margin: 0 0 10px; text-align: right; }
.toolbar button { font: inherit; padding: 4px 10px; cursor: pointer; }
@media print { .toolbar { display: none; } body { font-size: 8.5pt; } }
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


def render_shift_report(d: dict, report: ShiftReport) -> str:
    items = d["work_items"]
    matrix: dict[int, dict[int, float]] = {}
    worker_info: dict[int, dict] = {}
    for it in items:
        for w in it["workers"]:
            matrix.setdefault(w["worker_id"], {})[it["no"]] = float(w["hours"] or 0)
            worker_info[w["worker_id"]] = {"name": w["full_name"], "spec": w.get("speciality") or ""}

    contractor = (report.foreman.organization.name if report.foreman and report.foreman.organization
                  else (report.site.name if report.site else "—"))
    parts: list[str] = []
    parts.append(f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>Отчёт за смену · {_ru_date(report.report_date)}</title><style>{CSS}</style></head><body>
<div class="toolbar"><button onclick="window.print()">Печать (A4)</button></div>
<h1>ВЕЛЕССТРОЙМОНТАЖ · ОТЧЁТ ЗА СМЕНУ</h1>
<div class="sub">{report.site.name if report.site else ''} · сформировано системой учёта строительных работ</div>
<table class="hdr">
<tr><td class="v" style="width:14%">Дата смены</td><td class="v" style="width:26%">{_ru_date(report.report_date)}</td>
    <td class="v" style="width:14%">Смена</td><td class="v">{SHIFT_TITLE.get(report.shift, report.shift)}</td></tr>
<tr><td>Подрядчик</td><td class="v">{contractor}</td>
    <td>Статус отчёта</td><td class="v">{STATUS.get(report.status, report.status)}</td></tr>
<tr><td>Прораб (ФИО)</td><td class="v">{report.foreman.full_name if report.foreman else ''}</td>
    <td>Шифр прораба</td><td class="v">{(report.foreman.code if report.foreman else '') or '—'}</td></tr>
<tr><td>Погода</td><td class="v">{weather_line(report)}</td>
    <td>Отправлен</td><td class="v">{report.submitted_at.strftime('%d.%m.%Y %H:%M') if report.submitted_at else 'черновик'}</td></tr>
</table>""")

    # 1. работы + матрица занятости
    cols = 5 + (1 if items else 0) + len(items) + (2 if items else 0)
    parts.append('<h2>1. Выполнение работ за смену</h2><table><thead><tr>'
                 '<th style="width:6%">№ позиции по порядку</th>'
                 '<th>Наименование работ, место выполнения работ</th>'
                 '<th style="width:7%">Объём</th><th style="width:5%">Ед. изм.</th>'
                 '<th style="width:6%">Отраб. часы</th>')
    if items:
        parts.append('<th style="width:16%">ФИО рабочего</th>')
        for i in range(1, len(items) + 1):
            parts.append(f'<th style="width:3%">{i}</th>')
        parts.append('<th style="width:5%">Всего часов</th><th style="width:12%">Специальность</th>')
    parts.append("</tr></thead><tbody>")

    for it in items:
        cls = ' class="hidden"' if it["is_hidden"] else ""
        place = f' <span class="small">({it["work_place"]})</span>' if it["work_place"] else ""
        hidden_mark = " · скрытые работы" if it["is_hidden"] else ""
        parts.append(f'<tr{cls}><td class="c">{it["no"]}</td>'
                     f'<td class="name">{it["work_type"] or ""}{place}{hidden_mark}</td>'
                     f'<td class="n">{_f(it["volume"], 2)}</td><td class="c">{it["unit"] or ""}</td>'
                     f'<td class="n">{_f(it["hours"])}</td>')
        if items:
            parts.append(f'<td colspan="{len(items) + 3}"></td>')
        parts.append("</tr>")
        for k, ri in enumerate(it["rebar_items"] or [], start=1):
            parts.append(f'<tr class="detail"><td class="c">{it["no"]}.{k}</td>'
                         f'<td colspan="{cols - 1}">{ri["label"]}</td></tr>')
        if it["deviation_reason"]:
            parts.append(f'<tr class="detail"><td></td><td colspan="{cols - 1}">'
                         f'<b>Причина отклонения:</b> {it["deviation_reason"]}</td></tr>')

    if items:
        for wid, per_work in sorted(matrix.items(), key=lambda kv: worker_info[kv[0]]["name"]):
            info = worker_info[wid]
            total = sum(per_work.values())
            parts.append(f'<tr><td></td><td colspan="4"></td><td>{info["name"]}</td>')
            for i in range(1, len(items) + 1):
                v = per_work.get(i)
                parts.append(f'<td class="c">{_f(v) if v else ""}</td>')
            parts.append(f'<td class="c"><b>{_f(total)}</b></td><td class="small">{info["spec"]}</td></tr>')
        parts.append(f'<tr class="total"><td colspan="5"></td><td>Итого часов по работам</td>')
        grand = 0.0
        for i in range(1, len(items) + 1):
            s = sum(v.get(i, 0.0) for v in matrix.values())
            grand += s
            parts.append(f'<td class="c">{_f(s) if s else ""}</td>')
        parts.append(f'<td class="c">{_f(grand)}</td><td></td></tr>')
    parts.append("</tbody></table>")

    # 2. итоги под каждый вид работ
    by_type: dict[str, dict] = {}
    for it in items:
        a = by_type.setdefault(it["work_type"] or "Прочее", {"v": 0.0, "h": 0.0, "u": it["unit"] or ""})
        a["v"] += float(it["volume"] or 0)
        a["h"] += float(it["hours"] or 0)
    parts.append('<h2>2. Итоги под каждый вид работ</h2><table><thead><tr>'
                 '<th style="width:5%">№</th><th>Вид работ</th><th style="width:12%">Объём за смену</th>'
                 '<th style="width:10%">Ед.</th><th style="width:12%">Отраб. часы</th></tr></thead><tbody>')
    for i, (name, a) in enumerate(sorted(by_type.items()), start=1):
        parts.append(f'<tr><td class="c">{i}</td><td>{name}</td><td class="n">{_f(a["v"], 2)}</td>'
                     f'<td class="c">{a["u"]}</td><td class="n">{_f(a["h"])}</td></tr>')
    parts.append(f'<tr class="total"><td></td><td>ИТОГО</td><td class="n">'
                 f'{_f(sum(a["v"] for a in by_type.values()), 2)}</td><td></td>'
                 f'<td class="n">{_f(sum(a["h"] for a in by_type.values()))}</td></tr>'
                 '</tbody></table>')

    # 3. техника
    parts.append('<h2>3. Работа строительной техники</h2><table><thead><tr>'
                 '<th style="width:5%">№</th><th>Тип техники</th><th style="width:12%">Гос. номер</th>'
                 '<th style="width:12%">Машино-часы</th><th style="width:10%">Простой, ч</th>'
                 '<th>Причина простоя</th></tr></thead><tbody>')
    if not d["machinery_items"]:
        parts.append('<tr><td colspan="6" class="small">Техника в смену не задействована</td></tr>')
    for i, m in enumerate(d["machinery_items"], start=1):
        model = f' · {m["model"]}' if m["model"] else ""
        parts.append(f'<tr><td class="c">{i}</td><td>{m["type"] or "—"}{model}</td>'
                     f'<td class="c">{m["plate_number"] or ""}</td><td class="n">{_f(m["hours_work"])}</td>'
                     f'<td class="n">{_f(m["hours_idle"])}</td><td class="small">{m["idle_reason"] or ""}</td></tr>')
    if d["machinery_items"]:
        parts.append(f'<tr class="total"><td></td><td>ИТОГО машино-часов</td><td></td>'
                     f'<td class="n">{_f(d["totals"]["machinery_hours"])}</td>'
                     f'<td class="n">{_f(d["totals"]["idle_hours"])}</td><td></td></tr>')
    parts.append("</tbody></table>")

    # 4. бригада / табель
    parts.append('<h2>4. Бригада и табель рабочего времени</h2><table><thead><tr>'
                 '<th style="width:5%">№</th><th>ФИО</th><th style="width:16%">Специальность</th>'
                 '<th style="width:9%">Явка</th><th>Место выполнения работ</th>'
                 '<th style="width:9%">Часы</th></tr></thead><tbody>')
    for i, rc in enumerate(d["rollcall"], start=1):
        parts.append(f'<tr><td class="c">{i}</td><td>{rc["full_name"]}</td>'
                     f'<td class="small">{rc["speciality"] or ""}</td>'
                     f'<td class="c">{"вышел" if rc["present"] else (rc["absence_reason"] or "не вышел")}</td>'
                     f'<td class="small">{rc["work_place"] or "—"}</td>'
                     f'<td class="n">{_f(rc["hours"]) if rc["present"] else ""}</td></tr>')
    t = d["totals"]
    parts.append(f'<tr class="total"><td></td><td>ИТОГО: явка {t["brigade_present"]} из '
                 f'{t["brigade_total"]} чел.</td><td colspan="3">Всего часов за смену</td>'
                 f'<td class="n">{_f(t["timesheet_hours"])}</td></tr></tbody></table>')

    # 5. сумма часов и подписи
    parts.append(f'<h2>5. Сумма часов за смену</h2>'
                 f'<p><b>СУММА ЧАСОВ ЗА СМЕНУ: {_f(max(t["work_hours"], t["timesheet_hours"]))} ч</b> '
                 f'(табель — {_f(t["timesheet_hours"])} ч; работы — {_f(t["work_hours"])} ч; '
                 f'матрица занятости — {_f(t["matrix_hours"])} ч)</p>')
    sig = report.signature or {}
    office = report.office_signature or {}
    parts.append(f"""<div class="sign">
<div><div class="line"></div><div class="small">Прораб: {report.foreman.full_name if report.foreman else ''}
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
