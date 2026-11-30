"""Фирменные выгрузки Excel.

  * «Отчёт за смену» — ЭТАЛОННЫЙ ШАБЛОН ЗАКАЗЧИКА (services/shift_xlsx.py);
  * полный отчёт (3 листа), техника, табель — внутренние выгрузки;
  * журнал цеха, склад арматуры (4 разреза), свод армирования;
  * центр отчётов (произвольная таблица), импортные шаблоны справочников.

Фирменная шапка используется во всех выгрузках.
"""
from __future__ import annotations

import io
from datetime import date as _date
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

BRAND = "ВЕЛЕССТРОЙМОНТАЖ"
BRAND_SUB = "Система учёта строительных работ · Аэровокзальный комплекс «Аэропорт Горно-Алтайск»"

TITLE_FONT = Font(name="Arial", size=13, bold=True)
SUB_FONT = Font(name="Arial", size=9, italic=True, color="FF555555")
HEAD_FONT = Font(name="Arial", size=9, bold=True, color="FFFFFFFF")
BODY_FONT = Font(name="Arial", size=10)
BODY_BOLD = Font(name="Arial", size=10, bold=True)
SMALL_FONT = Font(name="Arial", size=8)
SMALL_BOLD = Font(name="Arial", size=8, bold=True)

HEAD_FILL = PatternFill("solid", fgColor="FF1F3B57")
TOTAL_FILL = PatternFill("solid", fgColor="FFDCE6F1")
ALT_FILL = PatternFill("solid", fgColor="FFF5F8FB")
WARN_FILL = PatternFill("solid", fgColor="FFFFF2CC")

THIN = Side(style="thin", color="FF9AA7B4")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
# wrap_text=False: перенос строк внутри ячеек запрещён — слово не разрывается
# посередине при печати (длинные текстовые строки формы объединяются ячейками
# merge_cells, поэтому текст целиком умещается в отведённой ширине).
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=False)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=False)
RIGHT = Alignment(horizontal="right", vertical="center", wrap_text=False)


def fmt_date(d) -> str:
    if isinstance(d, datetime):
        d = d.date()
    if isinstance(d, _date):
        return d.strftime("%d.%m.%Y")
    return str(d or "")


def fmt_num(v, digits: int = 1) -> str | float:
    if v is None:
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return round(f, digits) if digits else int(round(f))


def brand_header(ws: Worksheet, title: str, subtitle: str | None = None,
                 width: int = 8, row: int = 1) -> int:
    """Фирменная шапка. Возвращает номер следующей свободной строки."""
    last = get_column_letter(max(width, 1))
    ws.merge_cells(f"A{row}:{last}{row}")
    c = ws.cell(row=row, column=1, value=f"{BRAND} · {title}")
    c.font = TITLE_FONT
    c.alignment = LEFT
    ws.row_dimensions[row].height = 22
    row += 1
    ws.merge_cells(f"A{row}:{last}{row}")
    c = ws.cell(row=row, column=1, value=subtitle or BRAND_SUB)
    c.font = SUB_FONT
    c.alignment = LEFT
    row += 1
    ws.merge_cells(f"A{row}:{last}{row}")
    c = ws.cell(row=row, column=1,
                value=f"Сформировано: {datetime.now().strftime('%d.%m.%Y %H:%M')}")
    c.font = SUB_FONT
    c.alignment = LEFT
    return row + 2


def table_header(ws: Worksheet, row: int, headers: list[str], widths: list[int] | None = None) -> int:
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = HEAD_FONT
        c.fill = HEAD_FILL
        c.border = BOX
        c.alignment = CENTER
    ws.row_dimensions[row].height = 30
    if widths:
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
    return row + 1


def write_row(ws: Worksheet, row: int, values: list, *, bold: bool = False,
              fill: PatternFill | None = None, small: bool = False,
              aligns: list[Alignment] | None = None) -> int:
    for i, v in enumerate(values, start=1):
        c = ws.cell(row=row, column=i, value=v)
        if isinstance(v, str):
            c.data_type = "s"
        c.font = SMALL_BOLD if small and bold else SMALL_FONT if small else BODY_BOLD if bold else BODY_FONT
        c.border = BOX
        c.alignment = (aligns[i - 1] if aligns and i - 1 < len(aligns) else
                       RIGHT if isinstance(v, (int, float)) else LEFT)
        if fill:
            c.fill = fill
    return row + 1


_SHEET_BAD_CHARS = dict.fromkeys(map(ord, "\\/*?:[]"), "-")


def sheet_title(title: str) -> str:
    """Имя листа Excel: openpyxl запрещает \\ / * ? : [ ] и длину > 31."""
    return (str(title).translate(_SHEET_BAD_CHARS)[:31] or "Отчёт")


def stream_table(title: str, headers: list[str], rows, widths: list[int] | None = None,
                 subtitle: str | None = None) -> bytes:
    """Стриминговая сборка фирменной таблицы (этап C).

    write-only режим openpyxl: строки не хранятся в памяти воркбука —
    константные затраты на строку. Для больших выгрузок центра отчётов
    (десятки-сотни тысяч строк) это снимает риск OOM на сервере с 1 ГБ RAM.
    Визуально повторяет generic_table: фирменная шапка, заголовки, зебра.
    `rows` может быть генератором.
    """
    from openpyxl.cell import WriteOnlyCell

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(sheet_title(title))
    # оформление печати — по возможности (write-only поддерживает не всё)
    try:
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = 9  # A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_options.horizontalCentered = True
    except Exception:  # noqa: BLE001
        pass
    ws.freeze_panes = "A6"
    n_cols = max(len(headers), 1)
    ws_widths = widths or [max(12, min(40, 140 // n_cols))] * len(headers)
    for i, w in enumerate(ws_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    def _cell(value, font, align, fill=None):
        c = WriteOnlyCell(ws, value=value)
        c.font = font
        c.alignment = align
        c.border = BOX
        if fill:
            c.fill = fill
        return c

    ws.row_dimensions[1].height = 22
    ws.append([_cell(f"{BRAND} · {title}", TITLE_FONT, LEFT)])
    ws.append([_cell(subtitle or BRAND_SUB, SUB_FONT, LEFT)])
    ws.append([_cell(f"Сформировано: {datetime.now().strftime('%d.%m.%Y %H:%M')}",
                     SUB_FONT, LEFT)])
    ws.append([])
    ws.row_dimensions[5].height = 30
    ws.append([_cell(h, HEAD_FONT, CENTER, HEAD_FILL) for h in headers])
    for i, row in enumerate(rows):
        fill = ALT_FILL if i % 2 == 1 else None
        ws.append([_cell(v, SMALL_FONT,
                         RIGHT if isinstance(v, (int, float)) else LEFT, fill)
                   for v in row])
    return to_bytes(ws.parent)


def to_bytes(wb: Workbook) -> bytes:
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def freeze(ws: Worksheet, cell: str = "A1") -> None:
    ws.freeze_panes = cell


def set_landscape_a4(ws: Worksheet, fit_width: int = 1) -> None:
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = fit_width
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_options.horizontalCentered = True


def filename(prefix: str, d=None) -> str:
    stamp = (d or datetime.now()).strftime("%Y-%m-%d") if not isinstance(d, str) else d
    return f"{prefix}_{stamp}.xlsx"

# --------------------------------------------------------------------------- #
# имена файлов для HTTP-заголовков (кириллица → RFC 5987)
# --------------------------------------------------------------------------- #
_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "c",
    "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e",
    "ю": "yu", "я": "ya",
    "ә": "a", "ғ": "g", "қ": "k", "ң": "n", "ө": "o", "ұ": "u", "ү": "u", "һ": "h",
    "і": "i", "ө": "o", "ѕ": "s", "ј": "j", "љ": "lj", "њ": "nj", "ћ": "c", "ђ": "d",
    "ў": "u", "қ": "k", "ғ": "g",
    "«": "", "»": "", "№": "n", "—": "-", "–": "-", " ": "_",
}


def ascii_filename(name: str) -> str:
    """Latin-1-безопасное имя файла (для старых браузеров и curl)."""
    out = []
    for ch in name.lower():
        if ch in _TRANSLIT:
            out.append(_TRANSLIT[ch])
        elif ord(ch) < 128:
            out.append(ch)
        else:
            out.append("")
    safe = "".join(out)
    safe = "".join(c if (c.isalnum() or c in "._-") else "_" for c in safe)
    while "__" in safe:
        safe = safe.replace("__", "_")
    return safe.strip("_") or "file.xlsx"


def content_disposition(name: str, inline: bool = False) -> dict[str, str]:
    """Заголовок Content-Disposition с ASCII-fallback и filename* (RFC 5987)."""
    from urllib.parse import quote

    kind = "inline" if inline else "attachment"
    return {"Content-Disposition":
            f"{kind}; filename=\"{ascii_filename(name)}\"; filename*=UTF-8''{quote(name)}"}
