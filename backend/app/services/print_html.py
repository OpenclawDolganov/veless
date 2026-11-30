"""Браузерная печать A4 по тому же листу, из которого формируется Excel."""
from __future__ import annotations

from html import escape

from openpyxl.cell import MergedCell
from openpyxl.utils.cell import get_column_letter, range_boundaries
from sqlalchemy.orm import Session

from ..models import ShiftReport
from .shift_xlsx import LOGO_B64, MACHINERY_HEADING, build_shift_report
from .xlsx import HEAD_FILL, TOTAL_FILL, WARN_FILL

CSS = """
@page { size: A4 landscape; margin: 7mm; }
* { box-sizing: border-box; }
body { max-width: 283mm; margin: 0 auto; color: #111; font: 8pt Arial, sans-serif;
       print-color-adjust: exact; -webkit-print-color-adjust: exact; }
.headband { display: flex; align-items: center; margin: 0 0 3mm; }
.logo { display: block; max-width: 100%; height: auto; }
.htext { flex: 1; text-align: center; padding-left: 2mm; }
h1 { font-size: 12pt; margin: 0 0 2mm; }
.sub { font-style: italic; color: #555; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th, td { padding: 1px 3px; vertical-align: middle; white-space: pre-wrap;
         overflow-wrap: anywhere; }
.box { border: .5pt solid #9aa7b4; }
.head { background: #1f3b57; color: white; }
.total { background: #dce6f1; }
.warn { background: #fff2cc; }
.center { text-align: center; }
.right { text-align: right; }
.bold { font-weight: bold; }
.small { font-size: 7pt; }
.spacer { height: 2mm; }
.toolbar { margin: 2mm 0; text-align: right; }
.notice { margin-top: 2mm; padding: 1mm; }
@media print { .toolbar { display: none; } }
"""

FILL_CLASSES = {
    HEAD_FILL.fgColor.rgb: "head",
    TOTAL_FILL.fgColor.rgb: "total",
    WARN_FILL.fgColor.rgb: "warn",
}


def _render_row(cells, spans) -> str:
    parts = ["<tr>"]
    for cell in cells:
        if isinstance(cell, MergedCell):
            continue
        classes = []
        if cell.fill.patternType == "solid":
            classes.append(FILL_CLASSES.get(cell.fill.fgColor.rgb, ""))
        if cell.border.top.style:
            classes.append("box")
        if cell.alignment.horizontal in {"center", "right"}:
            classes.append(cell.alignment.horizontal)
        if cell.font.bold:
            classes.append("bold")
        if cell.font.sz and cell.font.sz <= 8:
            classes.append("small")
        if cell.value is None:
            classes.append("spacer")
        tag = "th" if "head" in classes else "td"
        span = spans.get(cell.coordinate, 1)
        colspan = f' colspan="{span}"' if span > 1 else ""
        scope = ' scope="col"' if tag == "th" else ""
        value = cell.value
        if isinstance(value, float) and value.is_integer():
            value = int(value)  # Excel показывает целые числа без дробной части.
        content = "" if value is None else escape(str(value))
        parts.append(f'<{tag}{colspan}{scope} class="{" ".join(classes)}">{content}</{tag}>')
    return "".join(parts) + "</tr>"


def render_shift_report(db: Session, report: ShiftReport, *, deadline: str, late: bool) -> str:
    ws = build_shift_report(db, report).active
    # Область печати задаёт сетку, в том числе для смены без работ.
    _, _, last_col, last_row = range_boundaries(ws.print_area.rsplit("!", 1)[-1])
    widths = [ws.column_dimensions[get_column_letter(col)].width for col in range(1, last_col + 1)]
    total_width = sum(widths)
    colgroup = "<colgroup>" + "".join(f'<col style="width:{w / total_width:.8%}">' for w in widths) + "</colgroup>"
    spans = {get_column_letter(r.min_col) + str(r.min_row): r.max_col - r.min_col + 1
             for r in ws.merged_cells.ranges}
    rows = {cells[0].row: _render_row(cells, spans)
            for cells in ws.iter_rows(min_row=4, max_row=last_row, max_col=last_col)}
    work_header = int(ws.print_title_rows.split(":")[0].strip("$"))
    machinery_title = next(row for row in range(work_header + 1, last_row + 1)
                           if ws.cell(row, 1).value == MACHINERY_HEADING)

    def body(start, stop):
        return "".join(rows[row] for row in range(start, stop))

    def table(start, stop, header_rows=0):
        header = f"<thead>{body(start, start + header_rows)}</thead>" if header_rows else ""
        return f"<table>{colgroup}{header}<tbody>{body(start + header_rows, stop)}</tbody></table>"

    logo = (f'<div style="width:{sum(widths[:2]) / total_width:.8%}">'
            f'<img class="logo" alt="ВелесстройМонтаж" src="data:image/png;base64,{LOGO_B64}"></div>'
            if LOGO_B64 else "")
    warning = ('' if report.signature else
               '<p class="notice warn">Отчёт не подписан — печать носит предварительный характер.</p>')
    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Отчёт за смену</title>'
        f'<style>{CSS}</style></head><body>'
        '<div class="toolbar"><button onclick="window.print()">Печать (A4)</button></div>'
        f'<div class="headband">{logo}<div class="htext"><h1>{escape(ws["C1"].value)}</h1>'
        f'<div class="sub">{escape(ws["C2"].value)}</div></div></div>'
        f'{table(4, work_header - 1)}'
        f'{table(work_header - 1, machinery_title, header_rows=2)}'
        f'{table(machinery_title, last_row + 1)}'
        f'{warning}<p class="small">Дедлайн отправки: {escape(str(deadline))}'
        f'{" · ОТПРАВЛЕН С ОПОЗДАНИЕМ" if late else ""}</p></body></html>'
    )
