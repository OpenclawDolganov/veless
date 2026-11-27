"""ЭТАЛОННАЯ ФОРМА ЗАКАЗЧИКА: «Отчёт за смену» (GET /api/reports/{id}/shift.xlsx).

Состав формы (по требованию заказчика):
  * шапка — дата, подрядчик, ДЕНЬ/НОЧЬ, ФИО и шифр прораба;
  * колонка A — «№ позиции по порядку» (сквозная нумерация);
  * работы с подпозициями-деталями «Ф16 А500 = 2170 кг (поз., альбом, шт)»
    и автосуммой объёма из деталей;
  * отраб. часы за смену;
  * матрица занятости рабочих по номерам работ (при >10 работ продолжается
    на том же листе — без ограничения в 10 колонок);
  * всего часов, специальность;
  * техника с гос. номером и машино-часами (и простоем);
  * итоги под каждый вид работ, сумма часов;
  * подписи прораба и начальника участка.

A4, альбомная ориентация, нормализованные шрифты (Arial).
"""
from __future__ import annotations

from datetime import date as _date

from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ShiftReport, User
from .xlsx import (
    ALT_FILL,
    BODY_BOLD,
    BODY_FONT,
    BOX,
    CENTER,
    HEAD_FILL,
    HEAD_FONT,
    LEFT,
    RIGHT,
    SMALL_FONT,
    SUB_FONT,
    TITLE_FONT,
    TOTAL_FILL,
    WARN_FILL,
    fmt_date,
    fmt_num,
    set_landscape_a4,
)

SHIFT_TITLE = {"day": "ДЕНЬ", "night": "НОЧЬ"}
MONTHS = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]


def _ru_date(d) -> str:
    if isinstance(d, str):
        return d
    if not isinstance(d, _date):
        d = getattr(d, "date", lambda: d)()
    return f"«{d.day:02d}» {MONTHS[d.month - 1]} {d.year} г."


def _num(v, digits=1):
    if v is None:
        return ""
    try:
        return round(float(v), digits)
    except (TypeError, ValueError):
        return v


def _style(cell, *, font=BODY_FONT, align=LEFT, fill=None, border=BOX):
    cell.font = font
    cell.alignment = align
    if fill:
        cell.fill = fill
    if border:
        cell.border = border
    return cell


def _work_place(item) -> str:
    parts = []
    if getattr(item, "section", None):
        parts.append(f"секция {item.section.name}")
    if getattr(item, "album", None):
        parts.append(f"альбом {item.album.code}")
    return ", ".join(parts)


def _detail_text(ri) -> str:
    """Подпозиция-деталь: «Ф16 А500 = 2170 кг (поз. 12, КЖ-15.1, 140 шт)»."""
    pos = ri.position
    d = int(pos.diameter) if pos and pos.diameter else None
    grade = (pos.grade if pos else "") or ""
    head = f"Ф{d} {grade}".strip() if d else "Арматура"
    album = pos.album_code if pos else ""
    pno = pos.position_no if pos else ""
    bits = [b for b in [f"поз. {pno}" if pno else "", album] if b]
    return f"{head} = {fmt_num(ri.weight, 1)} кг ({', '.join(bits)}, {fmt_num(ri.count, 0)} шт)"


# --------------------------------------------------------------------------- #
def build_shift_report(db: Session, report: ShiftReport, *, site_name: str | None = None) -> Workbook:
    """Сборка книги «Отчёт за смену»."""
    foreman: User = report.foreman
    site_name = site_name or (report.site.name if report.site else "—")
    contractor = (foreman.organization.name if foreman.organization else site_name)

    wb = Workbook()
    ws: Worksheet = wb.active
    ws.title = "Отчёт за смену"
    set_landscape_a4(ws)

    items = list(report.work_items)
    has_matrix = bool(items)
    matrix_first = 1 + (1 if has_matrix else 0)   # сквозная нумерация + колонка ФИО
    n_cols = max(6, matrix_first + len(items) + 1)  # №, работа, объём, ед., ч + матрица + всего

    widths = [10, 46, 12, 8, 10]
    if has_matrix:
        widths.append(34)                      # ФИО рабочего
        widths += [7] * len(items)             # номера работ
        widths.append(9)                       # всего часов
        widths.append(22)                      # специальность
    ws.column_dimensions["A"].width = widths[0]
    for i, w in enumerate(widths[1:], start=2):
        ws.column_dimensions[get_column_letter(i)].width = w

    last_col = get_column_letter(max(len(widths), 6))
    r = 1

    # --- шапка -------------------------------------------------------------
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _style(ws.cell(row=r, column=1,
                   value="ВЕЛЕССТРОЙМОНТАЖ · ОТЧЁТ ЗА СМЕНУ"), font=TITLE_FONT, align=CENTER, border=None)
    ws.row_dimensions[r].height = 22
    r += 1
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _style(ws.cell(row=r, column=1, value=site_name), font=SUB_FONT, align=CENTER, border=None)
    r += 2

    head_rows = [
        ("Дата смены", _ru_date(report.report_date),
         "Смена", SHIFT_TITLE.get(report.shift, report.shift)),
        ("Подрядчик", contractor,
         "Отчёт сформирован", (report.submitted_at.strftime("%d.%m.%Y %H:%M") if report.submitted_at
                               else "черновик")),
        ("Прораб (ФИО)", foreman.full_name,
         "Шифр прораба", foreman.code or "—"),
        ("Погода", f"{report.weather or '—'}"
                   + (f", {fmt_num(report.temperature_min)}…{fmt_num(report.temperature_max)} °C"
                      if report.temperature_min is not None or report.temperature_max is not None else ""),
         "Статус отчёта", {"draft": "черновик", "submitted": "отправлен",
                           "verified": "проверен", "returned": "возвращён"}.get(report.status, report.status)),
    ]
    for left_label, left_val, right_label, right_val in head_rows:
        _style(ws.cell(row=r, column=1, value=left_label), font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL)
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=max(2, n_cols // 2))
        _style(ws.cell(row=r, column=2, value=left_val), align=LEFT)
        for c in range(3, max(3, n_cols // 2 + 1)):
            _style(ws.cell(row=r, column=c, value=None), align=LEFT)
        mid = max(3, n_cols // 2 + 1)
        _style(ws.cell(row=r, column=mid, value=right_label), font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL)
        ws.merge_cells(start_row=r, start_column=mid + 1, end_row=r, end_column=n_cols)
        _style(ws.cell(row=r, column=mid + 1, value=right_val), align=LEFT)
        for c in range(mid + 2, n_cols + 1):
            _style(ws.cell(row=r, column=c, value=None), align=LEFT)
        r += 1
    r += 1

    # --- работы ------------------------------------------------------------
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _style(ws.cell(row=r, column=1, value="1. Выполнение работ за смену"), font=BODY_BOLD, align=LEFT, border=None)
    r += 1
    head_row = r
    headers = ["№ позиции\nпо порядку", "Наименование работ, место выполнения работ",
               "Объём", "Ед.\nизм.", "Отраб.\nчасы"]
    if has_matrix:
        headers += ["ФИО рабочего"] + [str(i) for i in range(1, len(items) + 1)] + ["Всего\nчасов", "Специальность"]
    for i, h in enumerate(headers, start=1):
        _style(ws.cell(row=r, column=i, value=h), font=HEAD_FONT, align=CENTER, fill=HEAD_FILL)
    ws.row_dimensions[r].height = 34
    r += 1

    hours_by_worker: dict[int, dict[int, float]] = {}   # worker_id → {номер работы: часы}
    worker_names: dict[int, str] = {}
    worker_specs: dict[int, str] = {}
    total_hours = 0.0
    volume_by_type: dict[str, float] = {}
    hours_by_type: dict[str, float] = {}
    no = 0
    fill_toggle = False

    for item in items:
        no += 1
        wt = item.work_type
        unit = (wt.unit.name if wt and wt.unit else "") or ""
        details = list(item.rebar_items or [])
        volume = float(item.volume or 0)
        if details:                       # автосумма объёма из деталей
            volume = round(sum(float(d.weight or 0) for d in details), 3)
        hours = float(item.hours or 0)
        place = _work_place(item)
        title = (wt.name if wt else "Работа") + (f" ({place})" if place else "")
        fill = ALT_FILL if fill_toggle else None
        fill_toggle = not fill_toggle

        _style(ws.cell(row=r, column=1, value=no), align=CENTER, fill=fill)
        _style(ws.cell(row=r, column=2, value=title), align=LEFT, fill=fill)
        _style(ws.cell(row=r, column=3, value=fmt_num(volume, 2)), align=RIGHT, fill=fill)
        _style(ws.cell(row=r, column=4, value=unit), align=CENTER, fill=fill)
        _style(ws.cell(row=r, column=5, value=fmt_num(hours, 1)), align=RIGHT, fill=fill)
        if has_matrix:
            for c in range(6, n_cols + 1):
                _style(ws.cell(row=r, column=c, value=None), align=CENTER, fill=fill)
        if item.is_hidden:
            _style(ws.cell(row=r, column=2), fill=WARN_FILL, font=BODY_BOLD)
        if item.deviation_reason:
            r += 1
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=n_cols)
            _style(ws.cell(row=r, column=2,
                           value=f"Причина отклонения: {item.deviation_reason}"),
                   font=SMALL_FONT, align=LEFT, fill=WARN_FILL)
            _style(ws.cell(row=r, column=1, value=None), fill=fill)
        r += 1

        # подпозиции-детали (арматура)
        for d in details:
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=max(2, n_cols))
            _style(ws.cell(row=r, column=1, value=f"{no}.{list(details).index(d) + 1}"),
                   font=SMALL_FONT, align=CENTER)
            _style(ws.cell(row=r, column=2, value=_detail_text(d)), font=SMALL_FONT, align=LEFT)
            for c in range(3, n_cols + 1):
                _style(ws.cell(row=r, column=c, value=None), font=SMALL_FONT)
            r += 1

        # исполнители работы → матрица занятости
        for ww in list(item.workers or []):
            hours_by_worker.setdefault(ww.worker_id, {})[no] = hours_by_worker.get(ww.worker_id, {}).get(no, 0.0) + float(ww.hours or 0)
            worker_names[ww.worker_id] = ww.worker.full_name if ww.worker else f"#{ww.worker_id}"
            spec = (ww.worker.speciality.name if ww.worker and ww.worker.speciality else "") or \
                   (ww.worker.position.name if ww.worker and ww.worker.position else "")
            worker_specs[ww.worker_id] = spec
        # табель (перекличка) — часы без привязки к работе попадают в «всего часов»
        total_hours += hours
        key = (wt.name if wt else "Прочее")
        volume_by_type[key] = volume_by_type.get(key, 0.0) + volume
        hours_by_type[key] = hours_by_type.get(key, 0.0) + hours

    # строки матрицы занятости рабочих
    if has_matrix:
        for wid, per_work in sorted(hours_by_worker.items(), key=lambda kv: worker_names.get(kv[0], "")):
            _style(ws.cell(row=r, column=1, value=None), align=CENTER)
            for c in range(2, 6):
                _style(ws.cell(row=r, column=c, value=None))
            _style(ws.cell(row=r, column=6, value=worker_names.get(wid, "")), align=LEFT)
            row_total = 0.0
            for i in range(1, len(items) + 1):
                h = per_work.get(i, 0.0)
                row_total += h
                _style(ws.cell(row=r, column=6 + i, value=fmt_num(h, 1) if h else None), align=CENTER)
            for c in range(6 + len(items) + 1, n_cols + 1):
                _style(ws.cell(row=r, column=c, value=None))
            _style(ws.cell(row=r, column=7 + len(items), value=fmt_num(row_total, 1)), align=CENTER, font=BODY_BOLD)
            _style(ws.cell(row=r, column=8 + len(items), value=worker_specs.get(wid, "")), align=LEFT, font=SMALL_FONT)
            r += 1
        # итог по колонкам матрицы
        _style(ws.cell(row=r, column=1, value=None), fill=TOTAL_FILL)
        for c in range(2, 6):
            _style(ws.cell(row=r, column=c, value=None), fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=6, value="Итого часов по работам"), font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL)
        col_sum = 0.0
        for i in range(1, len(items) + 1):
            s = sum(v.get(i, 0.0) for v in hours_by_worker.values())
            col_sum += s
            _style(ws.cell(row=r, column=6 + i, value=fmt_num(s, 1) if s else None),
                   font=BODY_BOLD, align=CENTER, fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=7 + len(items), value=fmt_num(col_sum, 1)),
               font=BODY_BOLD, align=CENTER, fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=8 + len(items), value=None), fill=TOTAL_FILL)
        r += 1

    # --- итоги под каждый вид работ ---------------------------------------
    r += 1
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _style(ws.cell(row=r, column=1, value="2. Итоги под каждый вид работ"), font=BODY_BOLD, align=LEFT, border=None)
    r += 1
    for i, h in enumerate(["№", "Вид работ", "Объём за смену", "Отраб. часы"], start=1):
        _style(ws.cell(row=r, column=i, value=h), font=HEAD_FONT, align=CENTER, fill=HEAD_FILL)
    r += 1
    k = 0
    for name, vol in sorted(volume_by_type.items()):
        k += 1
        _style(ws.cell(row=r, column=1, value=k), align=CENTER)
        _style(ws.cell(row=r, column=2, value=name), align=LEFT)
        _style(ws.cell(row=r, column=3, value=fmt_num(vol, 2)), align=RIGHT)
        _style(ws.cell(row=r, column=4, value=fmt_num(hours_by_type.get(name, 0.0), 1)), align=RIGHT)
        r += 1
    _style(ws.cell(row=r, column=1, value=None), fill=TOTAL_FILL)
    _style(ws.cell(row=r, column=2, value="ИТОГО"), font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL)
    _style(ws.cell(row=r, column=3, value=fmt_num(sum(volume_by_type.values()), 2)),
           font=BODY_BOLD, align=RIGHT, fill=TOTAL_FILL)
    _style(ws.cell(row=r, column=4, value=fmt_num(sum(hours_by_type.values()), 1)),
           font=BODY_BOLD, align=RIGHT, fill=TOTAL_FILL)
    r += 2

    # --- техника -----------------------------------------------------------
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _style(ws.cell(row=r, column=1, value="3. Работа строительной техники"), font=BODY_BOLD, align=LEFT, border=None)
    r += 1
    for i, h in enumerate(["№", "Тип техники", "Гос. номер", "Машино-часы", "Простой, ч", "Причина простоя"], start=1):
        _style(ws.cell(row=r, column=i, value=h), font=HEAD_FONT, align=CENTER, fill=HEAD_FILL)
    r += 1
    total_mh = total_idle = 0.0
    m_items = list(report.machinery_items or [])
    if not m_items:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        _style(ws.cell(row=r, column=1, value="Техника в смену не задействована"), font=SMALL_FONT, align=LEFT)
        r += 1
    for i, m in enumerate(m_items, start=1):
        mt = m.machinery.machinery_type.name if m.machinery and m.machinery.machinery_type else "—"
        total_mh += float(m.hours_work or 0)
        total_idle += float(m.hours_idle or 0)
        _style(ws.cell(row=r, column=1, value=i), align=CENTER)
        _style(ws.cell(row=r, column=2, value=mt), align=LEFT)
        _style(ws.cell(row=r, column=3, value=(m.machinery.plate_number if m.machinery else "") or ""), align=CENTER)
        _style(ws.cell(row=r, column=4, value=fmt_num(m.hours_work, 1)), align=RIGHT)
        _style(ws.cell(row=r, column=5, value=fmt_num(m.hours_idle, 1)), align=RIGHT)
        _style(ws.cell(row=r, column=6, value=m.idle_reason or ""), align=LEFT, font=SMALL_FONT)
        r += 1
    if m_items:
        _style(ws.cell(row=r, column=1, value=None), fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=2, value="ИТОГО машино-часов"), font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=3, value=None), fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=4, value=fmt_num(total_mh, 1)), font=BODY_BOLD, align=RIGHT, fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=5, value=fmt_num(total_idle, 1)), font=BODY_BOLD, align=RIGHT, fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=6, value=None), fill=TOTAL_FILL)
        r += 1
    r += 1

    # --- сумма часов -------------------------------------------------------
    rollcall = list(report.rollcall or [])
    present = [x for x in rollcall if x.present]
    timesheet_hours = sum(float(x.hours or 0) for x in present)
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _style(ws.cell(row=r, column=1,
                   value=(f"СУММА ЧАСОВ ЗА СМЕНУ: {fmt_num(max(total_hours, timesheet_hours), 1)} ч "
                          f"(бригада — {len(present)} чел. из {len(rollcall)}; "
                          f"табель — {fmt_num(timesheet_hours, 1)} ч)")),
           font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL)
    r += 2

    # --- подписи -----------------------------------------------------------
    _style(ws.cell(row=r, column=1, value="Прораб"), font=BODY_BOLD, align=LEFT, border=None)
    _style(ws.cell(row=r, column=2, value=foreman.full_name), align=LEFT, border=None)
    sig = report.signature or {}
    _style(ws.cell(row=r, column=3,
                   value=(f"подписано {sig.get('signed_at', '')[:16].replace('T', ' ')}" if sig else "не подписан")),
           font=SMALL_FONT, align=LEFT, border=None)
    _style(ws.cell(row=r, column=4, value="________________ / " + (foreman.full_name or ""), ),
           align=LEFT, border=None)
    r += 1
    chief = db.scalar(select(User).where(User.role == "manager", User.is_active.is_(True)))
    office_sig = report.office_signature or {}
    _style(ws.cell(row=r, column=1, value="Начальник участка"), font=BODY_BOLD, align=LEFT, border=None)
    _style(ws.cell(row=r, column=2, value=(chief.full_name if chief else "—")), align=LEFT, border=None)
    _style(ws.cell(row=r, column=3,
                   value=(f"ознакомлен {office_sig.get('signed_at', '')[:16].replace('T', ' ')}"
                          if office_sig else "—")), font=SMALL_FONT, align=LEFT, border=None)
    _style(ws.cell(row=r, column=4, value="________________ / " + ((chief.full_name if chief else "") or ""), ),
           align=LEFT, border=None)
    r += 2
    if report.return_reason:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=min(n_cols, 8))
        _style(ws.cell(row=r, column=1,
                       value=f"Замечания офиса (возврат №{report.return_count}): {report.return_reason}"),
               font=SMALL_FONT, align=LEFT, fill=WARN_FILL)
        r += 1

    # нормализованные шрифты + печать
    for row in ws.iter_rows(min_row=1, max_row=r, max_col=n_cols):
        for c in row:
            if c.font is None or not c.font.name:
                c.font = BODY_FONT
    ws.print_title_rows = f"{head_row}:{head_row}"
    ws.print_area = f"A1:{last_col}{r}"
    return wb


def shift_report_bytes(db: Session, report: ShiftReport, site_name: str | None = None) -> bytes:
    from .xlsx import to_bytes

    return to_bytes(build_shift_report(db, report, site_name=site_name))
