"""ЭТАЛОННАЯ ФОРМА ЗАКАЗЧИКА: «Отчёт за смену» (GET /api/reports/{id}/shift.xlsx).

Визуальный облик повторяет эталонный бланк заказчика
(«отчёт Терзич Горан 19.06.26 (1).xlsx»), но двуязычность исключена —
форма выводится только на русском языке. Одна таблица смены, в которой
ПОД каждой работой идут её подпозиции-детали (арматура) и привязанные
к работе материалы; справа — список рабочих с матрицей занятости по
номерам работ; внизу — «Сумма часов за смену»,
«По карнету» и подпись прораба.

Состав формы (по требованию заказчика):
  * шапка — объект, дата, подрядчик, ДЕНЬ/НОЧЬ, ФИО и шифр прораба;
  * колонка A — «№ позиции по контракту» (сквозная нумерация);
  * работы с подпозициями-деталями «Ф16 А500 = 2170 кг (поз., альбом, шт)»
    и автосуммой объёма из деталей;
  * материалы, привязанные к работе, отображаются под этой работой;
  * отраб. часы за смену;
  * матрица занятости рабочих по номерам работ (при >10 работ продолжается
    на том же листе — без ограничения в 10 колонок);
  * всего часов;
  * техника с гос. номером и машино-часами (и простоем);
  * сумма часов; блок «Итоги под каждый вид работ» ИСКЛЮЧЁН из формы;
  * подписи прораба и начальника участка.

A4, альбомная ориентация, нормализованные шрифты (Arial).
"""
from __future__ import annotations

import base64
import math
from datetime import date as _date
from io import BytesIO
from pathlib import Path

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import ShiftReport, User
from .print_html import weather_line
from .xlsx import (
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

# Логотип из эталонного бланка заказчика («отчёт Терзич Горан 19.06.26 (1).xlsx»)
# — размещается в форме отчёта сверху слева, как в образце.
LOGO_PATH = Path(__file__).resolve().parent.parent / "static" / "images" / "report-logo.png"
LOGO_B64 = ""           # заполняется при импорте (для HTML-печати)
if LOGO_PATH.exists():
    LOGO_B64 = base64.b64encode(LOGO_PATH.read_bytes()).decode()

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
    # wrap_text=False — запрет переноса текста внутри ячейки: части слов не
    # обрываются (форматирование под печать A4 альбомная ориентация).
    if align and align.wrap_text:
        align = Alignment(horizontal=align.horizontal, vertical=align.vertical,
                          wrap_text=False)
    cell.alignment = align
    if fill:
        cell.fill = fill
    if border:
        cell.border = border
    return cell


# --------------------------------------------------------------------------- #
# Подгонка текста в ячейку: перенос частей слов внутри ячейки исключён,
# поэтому текст должен ПОЛНОСТЬЮ помещаться в ячейку (или в объединённые
# ячейки). Для этого ширина колонок рассчитывается по реальному содержимому
# формы, а для самых длинных строк дополнительно уменьшается кегль Arial
# (не ниже MIN_FONT_PT). Ширина строки измеряется метриками шрифта
# Liberation Sans — он имеет метрики, совместимые с Arial.
# --------------------------------------------------------------------------- #
MIN_FONT_PT = 6.0      # минимальный читаемый кегль при сжатии
CELL_PAD_UNITS = 1.4   # запас ширины ячейки (поля печати) в символьных ед.

_FONT_FILES = {
    (False, False): "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    (True, False): "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    (False, True): "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
    (True, True): "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
}
_font_cache: dict = {}


def _pil_font(pt: float, bold: bool, italic: bool):
    key = (round(pt * 2), bold, italic)
    if key not in _font_cache:
        path = _FONT_FILES.get((bold, italic))
        try:
            from PIL import ImageFont
            _font_cache[key] = ImageFont.truetype(path, max(4, int(round(pt * 4))))
        except Exception:                   # pragma: no cover — нет PIL/шрифта
            _font_cache[key] = None
    return _font_cache[key]


def _text_units(text, pt: float = 10.0, bold: bool = False,
                italic: bool = False) -> float:
    """Ширина однострочного текста в символьных единицах ширины колонок
    Excel (при базовом шрифте 10 pt); перенос не допускается."""
    s = " ".join(str(text or "").split())
    if not s:
        return 0.0
    f = _pil_font(pt, bold, italic)
    reference = _pil_font(10.0, False, False)
    if f is not None and reference is not None:
        # Excel задаёт ширину в количестве цифр стандартного шрифта, не в em.
        return f.getlength(s) / reference.getlength("0")
    return len(s) * pt / 10.0  # консервативная оценка при отсутствии шрифта


def _fit(text, avail_width: float, base_pt: float, *, bold=False,
         italic=False) -> float:
    """Кегль, при котором однострочный текст целиком вмещается в
    `avail_width` символьных единиц колонки."""
    avail = max(avail_width - CELL_PAD_UNITS, 1.0)
    w10 = _text_units(text, 10.0, bold, italic)
    if w10 * base_pt / 10.0 <= avail:
        return base_pt
    pt = 10.0 * avail / w10 if w10 else base_pt
    return max(MIN_FONT_PT, min(base_pt, math.floor(pt * 2) / 2))


def _font_at(base_font, pt: float):
    """Копия шрифта с уменьшенным кеглем (если подгонка требует smaller)."""
    if pt >= (base_font.size or 10):
        return base_font
    from openpyxl.styles import Font
    return Font(name=base_font.name, size=pt, bold=base_font.bold,
                italic=base_font.italic, color=base_font.color)


def _put(ws, row, col, value, *, font=BODY_FONT, align=LEFT, fill=None,
         border=BOX, avail_width=None):
    """Стилизация ячейки с автоподгонкой кегля: текст целиком помещается в
    ячейку/объединённые ячейки без переноса частей слов."""
    if avail_width is not None and isinstance(value, str) and value.strip():
        font = _font_at(font, _fit(value, avail_width, font.size or 10,
                                   bold=bool(font.bold),
                                   italic=bool(font.italic)))
    cell = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str):
        cell.data_type = "s"
    return _style(cell,
                  font=font, align=align, fill=fill, border=border)


# --------------------------------------------------------------------------- #
# размеры ячеек под печать A4 (landscape): ширина строки формы не должна
# превышать ~175 символьных единиц шрифта Arial 10 — иначе Excel уменьшает
# масштаб и текст мелче; вместо этого длинные текстовые строки объединяются
# ячейками (merge), а высота строк подбирается под однострочный текст.
A4_LANDSCAPE_MAX_WIDTH = 175.0


def _fit_widths(widths: list[float], limit: float = A4_LANDSCAPE_MAX_WIDTH,
                minimums: list[float] | None = None) -> list[float]:
    """Суммарная ширина колонок ≤ ширины листа A4 (альбомная): колонки
    сжимаются пропорционально, минимальная ширина — 4 ед."""
    minimums = minimums or [4.0] * len(widths)
    widths = [max(w, m) for w, m in zip(widths, minimums)]
    total = sum(widths)
    if total <= limit:
        return widths
    min_total = sum(minimums)
    if min_total <= limit:
        scale = (limit - min_total) / (total - min_total)
        return [m + (w - m) * scale for w, m in zip(widths, minimums)]
    k = limit / total
    out = [max(4.0, round(w * k, 1)) for w in widths]
    # точная подгонка остатка в последнюю широкую колонку
    over = sum(out) - limit
    if over > 0:
        i = max(range(len(out)), key=lambda x: out[x])
        out[i] = max(4.0, round(out[i] - over, 1))
    return out


def _work_place(item) -> str:
    parts = []
    if getattr(item, "section", None):
        parts.append(f"секция {item.section.name}")
    if getattr(item, "album", None):
        parts.append(f"альбом {item.album.code}")
    if item.construction:
        parts.append(f"{item.construction.designation} · {item.construction.name}")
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


def _material_text(mi) -> str:
    """Материал, привязанный к работе: «Материал — 25.0 шт · примечание»."""
    name = (mi.manual_name or (mi.material.name if mi.material else None)
            or (mi.material_type.name if mi.material_type else None) or "Материал")
    unit = mi.unit.name if mi.unit else ""
    txt = f"{name} — {fmt_num(mi.quantity, 3)} {unit}".rstrip()
    if mi.construction:
        txt += f" · {mi.construction.designation} · {mi.construction.name}"
    if mi.note:
        txt += f" · {mi.note}"
    return txt


def _materials_of(item) -> list:
    """Материалы, привязанные к этой работе (отображаются под ней в форме)."""
    report = item.report
    return [m for m in (report.material_items or []) if m.work_item_id == item.id]


# --------------------------------------------------------------------------- #
def build_shift_report(db: Session, report: ShiftReport, *, site_name: str | None = None) -> Workbook:
    """Сборка книги «Отчёт за смену» — по образцу бланка заказчика."""
    foreman: User = report.foreman
    site_name = site_name or (report.site.name if report.site else "—")
    contractor = (foreman.organization.name if foreman.organization else site_name)

    wb = Workbook()
    ws: Worksheet = wb.active
    ws.title = "Отчёт за смену"
    set_landscape_a4(ws)

    items = list(report.work_items)
    present = [rc for rc in (report.rollcall or []) if rc.present]
    has_matrix = bool(items or present)
    n_cols = max(8, 7 + len(items))  # пять колонок работ, ФИО, работы и всего

    # --- предварительный сбор текстов формы (для расчёта ширины колонок:
    # текст должен целиком помещаться в ячейку/объединённые ячейки) --------
    work_titles: list[str] = []
    detail_texts: list[str] = []
    material_texts: list[str] = []
    for item in items:
        wt = item.work_type
        details = list(item.rebar_items or [])
        place = _work_place(item)
        title = ((item.manual_name or (wt.name if wt else "Работа")) + (f" ({place})" if place else "")
                 + (" · скрытые работы" if item.is_hidden else ""))
        work_titles.append(title)
        detail_texts += [_detail_text(d) for d in details]
        material_texts += ["Материал: " + _material_text(m) for m in _materials_of(item)]
    loose_materials = [m for m in (report.material_items or []) if not m.work_item_id]
    material_texts += ["Материал (без привязки к работе): " + _material_text(m)
                       for m in loose_materials]

    worker_names: dict[int, str] = {}
    for rc in present:
        worker_names[rc.worker_id] = rc.worker.full_name if rc.worker else f"#{rc.worker_id}"
    if has_matrix:
        for item in items:
            for ww in list(item.workers or []):
                worker_names[ww.worker_id] = (ww.worker.full_name if ww.worker
                                              else f"#{ww.worker_id}")

    # ширина колонок по реальному содержимому (Arial-метрики), с последующей
    # подгонкой суммарной ширины под лист A4 (альбомная ориентация)
    def _w(texts, base=10.0, bold=False, minimum=4.0, maximum=None):
        need = max((_text_units(t, base, bold) for t in texts), default=minimum)
        need += CELL_PAD_UNITS
        return min(maximum, max(minimum, round(need, 1))) if maximum else max(minimum, round(need, 1))

    widths = [
        _w(["№ позиции по контракту"], minimum=6.0, maximum=12.0),                  # A: № / подписи
        _w(work_titles, base=10.0, bold=True, minimum=24.0, maximum=60.0),          # B: наименование работ
        _w(["Итого выполнено", "Простой, ч"], minimum=9.0, maximum=13.0),           # C: объём
        _w(["Ед. изм."], minimum=7.0, maximum=9.0),                                  # D: единица
        _w(["Отраб. часы за смену", "Гос. номер"], minimum=8.0, maximum=12.0),      # E: часы
    ]
    if has_matrix:
        widths.append(_w(list(worker_names.values()), minimum=16.0, maximum=34.0))  # ФИО рабочих
        widths += [5.0] * len(items)                                                # номера работ
        widths.append(_w(["К-во отработанных часов", "ИТОГО машино-часов"],
                         minimum=9.0, maximum=12.0))                                # всего часов
        # колонки «использованная техника» и «машино-часы» из таблицы смены
        # ИСКЛЮЧЕНЫ: дублирование информации по технике устранено — все
        # данные о технике выводятся только внизу формы (раздел
        # «2. Работа строительной техники»), как в эталонном бланке.
    while len(widths) < n_cols:
        widths.append(12)
    # Минимальные ширины оставляют текст читаемым при 6 pt и не разрезают слова.
    minimums = [4.0] * n_cols
    def reserve(col, texts, *, bold=False):
        minimums[col] = max(minimums[col], _w(texts, base=MIN_FONT_PT, bold=bold))

    reserve(0, ["№ позиции по контракту", "№"], bold=True)
    reserve(1, work_titles + ["Наименование вида строительных работ, оси, отметки", "Тип техники"], bold=True)
    reserve(2, ["Итого выполнено", "Гос. номер"], bold=True)
    reserve(3, ["Ед. изм.", "Машино-часы"], bold=True)
    reserve(4, ["Отраб. часы за смену", "Простой, ч"], bold=True)
    machinery = list(report.machinery_items or [])
    reserve(1, [(m.machinery.machinery_type.name if m.machinery and m.machinery.machinery_type else "—")
                for m in machinery])
    reserve(2, [(m.machinery.plate_number if m.machinery else "") or "" for m in machinery])
    reserve(5, [m.idle_reason or "" for m in machinery] + ["Причина простоя"], bold=True)
    if has_matrix:
        reserve(5, list(worker_names.values()) + ["Список рабочих", "Итого часов по работам", "Причина простоя"], bold=True)
        reserve(6 + len(items), ["К-во отработанных часов"], bold=True)
    mid = max(4, n_cols // 2 + 1)

    def reserve_group(start, end, texts, *, bold=False):
        needed = _w(texts, base=MIN_FONT_PT, bold=bold)
        deficit = needed - sum(minimums[start:end])
        if deficit > 0:
            minimums[max(range(start, end), key=lambda i: minimums[i])] += deficit

    reserve_group(0, 2, ["Ф.И.О. прораба (мастера)"], bold=True)
    reserve_group(2, mid, [site_name, weather_line(report), foreman.full_name])
    reserve_group(mid, mid + 2, ["Шифр прораба", "Статус отчёта", "Обозначить", "Подрядчик"], bold=True)
    reserve_group(mid + 2, n_cols, [contractor, "☑ ДЕНЬ      ☐ НОЧЬ", foreman.code or "—"])
    reserve_group(5, n_cols, ["ОТЧЁТ О ВЫПОЛНЕННЫХ РАБОТАХ ЗА СМЕНУ"], bold=True)
    reserve_group(5, n_cols, [f"ВЕЛЕССТРОЙМОНТАЖ — {site_name}"])
    # форматирование под печать A4 (landscape): суммарная ширина колонок не
    # превышает ширину листа — колонки сжимаются пропорционально, а длинные
    # строки дополнительно уменьшают кегль (перенос частей слов исключён)
    widths = _fit_widths(widths, minimums=minimums)
    ws.column_dimensions["A"].width = widths[0]
    for i, w in enumerate(widths[1:], start=2):
        ws.column_dimensions[get_column_letter(i)].width = w

    last_col = get_column_letter(max(len(widths), n_cols))
    r = 1

    # --- шапка -------------------------------------------------------------
    # Логотип — сверху слева, как в эталонном бланке заказчика.
    if LOGO_PATH.exists():
        try:
            logo = XLImage(str(LOGO_PATH))          # 420×65 px
            logo.anchor = "A1"
            ws.add_image(logo)
        except Exception:                           # pragma: no cover
            pass
    ws.row_dimensions[1].height = 30                # место под логотип (слева)
    ws.merge_cells(f"F{r}:{last_col}{r}")           # заголовок — справа от логотипа
    _put(ws, r, 6, "ОТЧЁТ О ВЫПОЛНЕННЫХ РАБОТАХ ЗА СМЕНУ",
         font=TITLE_FONT, align=CENTER, border=None,
         avail_width=sum(widths[5:]))
    r += 1
    ws.merge_cells(f"F{r}:{last_col}{r}")
    _put(ws, r, 6, f"ВЕЛЕССТРОЙМОНТАЖ — {site_name}",
         font=SUB_FONT, align=CENTER, border=None,
         avail_width=sum(widths[5:]))
    r += 2

    shift_mark = ("☑ ДЕНЬ      ☐ НОЧЬ" if report.shift == "day"
                  else "☐ ДЕНЬ      ☑ НОЧЬ")
    head_rows = [
        ("Объект", site_name,
         "Обозначить", shift_mark),
        ("Дата смены", _ru_date(report.report_date),
         "Подрядчик", contractor),
        ("Ф.И.О. прораба (мастера)", foreman.full_name,
         "Шифр прораба", foreman.code or "—"),
        ("Погода", weather_line(report),
         "Статус отчёта", {"draft": "черновик", "submitted": "отправлен",
                           "verified": "проверен", "returned": "возвращён"}.get(report.status, report.status)),
    ]
    for left_label, left_val, right_label, right_val in head_rows:
        # левая метка занимает колонки A+B (широкие), значение — C..середина;
        # так весь текст помещается в ячейки без переноса частей слов
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        _put(ws, r, 1, left_label, font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL,
             avail_width=widths[0] + widths[1])
        _style(ws.cell(row=r, column=2, value=None), fill=TOTAL_FILL, border=BOX)
        mid = max(4, n_cols // 2 + 1)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=mid)
        _put(ws, r, 3, left_val, align=LEFT,
             avail_width=sum(widths[2:mid]))
        for c in range(4, mid + 1):
            _style(ws.cell(row=r, column=c, value=None), align=LEFT)
        ws.merge_cells(start_row=r, start_column=mid + 1, end_row=r, end_column=mid + 2)
        _put(ws, r, mid + 1, right_label, font=BODY_BOLD, align=LEFT,
             fill=TOTAL_FILL, avail_width=widths[mid] + widths[mid + 1])
        _style(ws.cell(row=r, column=mid + 2, value=None), fill=TOTAL_FILL, border=BOX)
        ws.merge_cells(start_row=r, start_column=mid + 3, end_row=r, end_column=n_cols)
        _put(ws, r, mid + 3, right_val, align=LEFT,
             avail_width=sum(widths[mid + 2:n_cols]))
        for c in range(mid + 4, n_cols + 1):
            _style(ws.cell(row=r, column=c, value=None), align=LEFT)
        r += 1
    r += 1

    # --- работы ------------------------------------------------------------
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _style(ws.cell(row=r, column=1, value="1. Выполнение работ за смену "
                                          "(материалы указаны под своей работой)"),
           font=BODY_BOLD, align=LEFT, border=None)
    r += 1
    head_row = r
    headers = ["№ позиции по контракту",
               "Наименование вида строительных работ, оси, отметки",
               "Итого выполнено", "Ед. изм.",
               "Отраб. часы за смену"]
    if has_matrix:
        # Колонки техники («Использованная техника», «Машино-часы») из
        # таблицы смены ИСКЛЮЧЕНЫ: дублирование информации по технике
        # устранено — все данные о технике выводятся только один раз, внизу
        # формы (раздел «2. Работа строительной техники»).
        headers += ["Список рабочих"] + [str(i) for i in range(1, len(items) + 1)] \
                   + ["К-во отработанных часов"]
    for i, h in enumerate(headers, start=1):
        # шапки колонок — однострочные: кегль подбирается под ширину колонки,
        # текст целиком помещается в ячейку без переноса частей слов
        _put(ws, r, i, h, font=HEAD_FONT, align=CENTER, fill=HEAD_FILL,
             avail_width=widths[i - 1])
    ws.row_dimensions[r].height = 24
    r += 1

    hours_by_worker: dict[int, dict[int, float]] = {rc.worker_id: {} for rc in present}
    total_hours = 0.0
    no = 0

    for item in items:
        no += 1
        wt = item.work_type
        unit = item.manual_unit.name if item.manual_unit else (wt.unit.name if wt and wt.unit else "")
        details = list(item.rebar_items or [])
        materials = _materials_of(item)
        volume = float(item.volume or 0)
        if details:                       # автосумма объёма из деталей
            volume = round(sum(float(d.weight or 0) for d in details), 3)
        hours = float(item.hours or 0)
        place = _work_place(item)
        title = (item.manual_name or (wt.name if wt else "Работа")) + (f" ({place})" if place else "")
        if item.is_hidden:
            title += " · скрытые работы"

        _style(ws.cell(row=r, column=1, value=no), align=CENTER)
        _put(ws, r, 2, title, align=LEFT, font=BODY_BOLD,
             fill=WARN_FILL if item.is_hidden else None,
             avail_width=widths[1])
        _style(ws.cell(row=r, column=3, value=fmt_num(volume, 2)), align=RIGHT)
        _style(ws.cell(row=r, column=4, value=unit), align=CENTER)
        _style(ws.cell(row=r, column=5, value=fmt_num(hours, 1)), align=RIGHT)
        # размер ячейки под однострочный текст без переноса слов
        ws.row_dimensions[r].height = 15.0
        if has_matrix:
            for c in range(6, n_cols + 1):
                _style(ws.cell(row=r, column=c, value=None), align=CENTER)
        if item.deviation_reason:
            r += 1
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=n_cols)
            _put(ws, r, 2, f"Причина отклонения: {item.deviation_reason}",
                 font=SMALL_FONT, align=LEFT, fill=WARN_FILL,
                 avail_width=sum(widths[1:n_cols]))
            _style(ws.cell(row=r, column=1, value=None))
        r += 1

        # подпозиции-детали (арматура) — под своей работой
        for k, d in enumerate(details, start=1):
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=n_cols)
            _style(ws.cell(row=r, column=1, value=f"{no}.{k}"),
                   font=SMALL_FONT, align=CENTER)
            dtxt = _detail_text(d)
            _put(ws, r, 2, dtxt, font=SMALL_FONT, align=LEFT,
                 avail_width=sum(widths[1:n_cols]))
            for c in range(3, n_cols + 1):
                _style(ws.cell(row=r, column=c, value=None), font=SMALL_FONT)
            ws.row_dimensions[r].height = 12.5   # одна строка, перенос запрещён
            r += 1

        # материалы, привязанные к работе, — сразу под ней (как детали)
        for k, m in enumerate(materials, start=1):
            ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=n_cols)
            _style(ws.cell(row=r, column=1, value=f"м.{no}.{k}"),
                   font=SMALL_FONT, align=CENTER)
            mtxt = "Материал: " + _material_text(m)
            _put(ws, r, 2, mtxt, font=SMALL_FONT, align=LEFT,
                 avail_width=sum(widths[1:n_cols]))
            for c in range(3, n_cols + 1):
                _style(ws.cell(row=r, column=c, value=None), font=SMALL_FONT)
            ws.row_dimensions[r].height = 12.5
            r += 1

        # исполнители работы → матрица занятости
        # ФИО собраны заранее — см. расчёт ширины колонок.
        for ww in list(item.workers or []):
            per = hours_by_worker.setdefault(ww.worker_id, {})
            per[no] = per.get(no, 0.0) + float(ww.hours or 0)
        total_hours += hours

    # материалы без привязки к работе — общим списком после работ
    # (loose_materials собраны заранее при расчёте ширины колонок)
    for k, m in enumerate(loose_materials, start=1):
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=n_cols)
        _style(ws.cell(row=r, column=1, value=f"м.{k}"), font=SMALL_FONT, align=CENTER)
        _put(ws, r, 2, "Материал (без привязки к работе): " + _material_text(m),
             font=SMALL_FONT, align=LEFT, avail_width=sum(widths[1:n_cols]))
        for c in range(3, n_cols + 1):
            _style(ws.cell(row=r, column=c, value=None), font=SMALL_FONT)
        r += 1
    if loose_materials:
        r += 1

    # строки матрицы занятости рабочих
    if has_matrix:
        for wid, per_work in sorted(hours_by_worker.items(), key=lambda kv: worker_names.get(kv[0], "")):
            _style(ws.cell(row=r, column=1, value=None), align=CENTER)
            for c in range(2, 6):
                _style(ws.cell(row=r, column=c, value=None))
            wname = worker_names.get(wid, "")
            _put(ws, r, 6, wname, align=LEFT, avail_width=widths[5])
            row_total = 0.0
            for i in range(1, len(items) + 1):
                h = per_work.get(i, 0.0)
                row_total += h
                _style(ws.cell(row=r, column=6 + i, value=fmt_num(h, 1) if h else None), align=CENTER)
            for c in range(6 + len(items) + 1, n_cols + 1):
                _style(ws.cell(row=r, column=c, value=None))
            _style(ws.cell(row=r, column=7 + len(items), value=fmt_num(row_total, 1)), align=CENTER, font=BODY_BOLD)
            # высота под однострочный ФИО (перенос слов в ячейке исключён)
            ws.row_dimensions[r].height = 14.0
            r += 1
        # итог по колонкам матрицы
        _style(ws.cell(row=r, column=1, value=None), fill=TOTAL_FILL)
        for c in range(2, 6):
            _style(ws.cell(row=r, column=c, value=None), fill=TOTAL_FILL)
        _put(ws, r, 6, "Итого часов по работам", font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL,
             avail_width=widths[5])
        col_sum = 0.0
        for i in range(1, len(items) + 1):
            s = sum(v.get(i, 0.0) for v in hours_by_worker.values())
            col_sum += s
            _style(ws.cell(row=r, column=6 + i, value=fmt_num(s, 1) if s else None),
                   font=BODY_BOLD, align=CENTER, fill=TOTAL_FILL)
        _style(ws.cell(row=r, column=7 + len(items), value=fmt_num(col_sum, 1)),
               font=BODY_BOLD, align=CENTER, fill=TOTAL_FILL)
        r += 1

    # «2. Итоги под каждый вид работ» — блок исключён из формы по требованию
    # заказчика: объём и часы уже показаны в строке каждой работы, а материалы
    # выводятся под той работой, к которой привязаны.

    # --- техника (справочный блок под таблицей смены) ----------------------
    ws.merge_cells(f"A{r}:{last_col}{r}")
    _put(ws, r, 1, "2. Работа строительной техники (использованная техника)",
         font=BODY_BOLD, align=LEFT, border=None,
         avail_width=sum(widths))
    r += 1
    mach_headers = ["№", "Тип техники", "Гос. номер", "Машино-часы", "Простой, ч", "Причина простоя"]
    # Ширина таблицы техники соответствует фактической ширине столбцов листа.
    mach_w = widths[:len(mach_headers)]
    for i, h in enumerate(mach_headers, start=1):
        _put(ws, r, i, h, font=HEAD_FONT, align=CENTER, fill=HEAD_FILL,
             avail_width=mach_w[i - 1])
    ws.row_dimensions[r].height = 15
    r += 1
    total_mh = total_idle = 0.0
    m_items = machinery
    if not m_items:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        _style(ws.cell(row=r, column=1, value="Техника в смену не задействована"), font=SMALL_FONT, align=LEFT)
        r += 1
    for i, m in enumerate(m_items, start=1):
        mt = m.machinery.machinery_type.name if m.machinery and m.machinery.machinery_type else "—"
        total_mh += float(m.hours_work or 0)
        total_idle += float(m.hours_idle or 0)
        _style(ws.cell(row=r, column=1, value=i), align=CENTER)
        _put(ws, r, 2, mt, align=LEFT, avail_width=mach_w[1])
        _put(ws, r, 3, (m.machinery.plate_number if m.machinery else "") or "",
             align=CENTER, avail_width=mach_w[2])
        _style(ws.cell(row=r, column=4, value=fmt_num(m.hours_work, 1)), align=RIGHT)
        _style(ws.cell(row=r, column=5, value=fmt_num(m.hours_idle, 1)), align=RIGHT)
        _put(ws, r, 6, m.idle_reason or "", align=LEFT, font=SMALL_FONT,
             avail_width=mach_w[5])
        ws.row_dimensions[r].height = 14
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
    ws.merge_cells(f"A{r}:B{r}")
    _put(ws, r, 1, "Сумма часов за смену",
         font=BODY_BOLD, align=LEFT, fill=TOTAL_FILL,
         avail_width=widths[0] + widths[1])
    _style(ws.cell(row=r, column=2, value=None), fill=TOTAL_FILL)
    _style(ws.cell(row=r, column=3, value=fmt_num(max(total_hours, timesheet_hours), 1)),
           font=TITLE_FONT, align=CENTER, fill=TOTAL_FILL)
    ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=n_cols)
    _put(ws, r, 4,
         f"(работы — {fmt_num(total_hours, 1)} ч; табель / по карнету — "
         f"{fmt_num(timesheet_hours, 1)} ч; явка — {len(present)} чел. из "
         f"{len(rollcall)}; техника — {fmt_num(total_mh, 1)} маш.-ч, простой "
         f"{fmt_num(total_idle, 1)} ч)",
         font=SMALL_FONT, align=LEFT, fill=TOTAL_FILL,
         avail_width=sum(widths[3:n_cols]))
    r += 2

    # --- подписи -----------------------------------------------------------
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    _put(ws, r, 1, "Подпись прораба", font=BODY_BOLD, align=LEFT,
         border=None, avail_width=widths[0] + widths[1])
    sig = report.signature or {}
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    _put(ws, r, 3,
         (f"подписано {sig.get('signed_at', '')[:16].replace('T', ' ')}" if sig else "не подписан"),
         font=SMALL_FONT, align=LEFT, border=None,
         avail_width=widths[2] + widths[3])
    ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=n_cols)
    _put(ws, r, 5, "________________ / " + (foreman.full_name or ""),
         align=LEFT, border=None, avail_width=sum(widths[4:n_cols]))
    r += 1
    chief = db.scalar(select(User).where(User.role == "manager", User.is_active.is_(True)))
    office_sig = report.office_signature or {}
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    _put(ws, r, 1, "Начальник участка", font=BODY_BOLD, align=LEFT,
         border=None, avail_width=widths[0] + widths[1])
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    _put(ws, r, 3,
         (f"ознакомлен {office_sig.get('signed_at', '')[:16].replace('T', ' ')}"
          if office_sig else "—"), font=SMALL_FONT, align=LEFT, border=None,
         avail_width=widths[2] + widths[3])
    ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=n_cols)
    _put(ws, r, 5, "________________ / " + ((chief.full_name if chief else "") or ""),
         align=LEFT, border=None, avail_width=sum(widths[4:n_cols]))
    r += 2
    if report.return_reason:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=n_cols)
        _put(ws, r, 1,
             f"Замечания офиса (возврат №{report.return_count}): {report.return_reason}",
             font=SMALL_FONT, align=LEFT, fill=WARN_FILL,
             avail_width=sum(widths[:n_cols]))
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
