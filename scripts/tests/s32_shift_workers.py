"""Worker list and column layout in the shift report exports."""
from contextlib import closing
from datetime import timedelta
from html import escape
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
import sys

from openpyxl import load_workbook
from openpyxl.cell import MergedCell
from openpyxl.utils import get_column_letter
from PIL import ImageFont
from _harness import Suite, run, today


class Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.table = []
            self.tables.append(self.table)
        elif tag == "tr" and self.table is not None:
            self.row = []
            self.table.append(self.row)
        elif tag in ("td", "th") and self.row is not None:
            self.cell = [int(dict(attrs).get("colspan", 1)), ""]
            self.row.append(self.cell)

    def handle_data(self, data):
        if self.cell is not None:
            self.cell[1] += data

    def handle_endtag(self, tag):
        if tag in ("td", "th"):
            self.cell = None
        elif tag == "tr":
            self.row = None
        elif tag == "table":
            self.table = None


def body(s):
    with closing(s.client("prorab")) as pro, closing(s.client("admin")) as admin:
        workers = pro.get("/api/workers/search", params={"q": "а", "limit": 3}).raise_for_status().json()["items"]
        day = (today() - timedelta(days=100)).isoformat()
        report = pro.get("/api/daily-report", params={"on_date": day}).raise_for_status().json()
        path = f"/api/reports/{report['id']}"
        try:
            pro.post("/api/reports/rollcall", json={"day": day, "shift": "day", "brigade": [
                {"worker_id": workers[0]["id"], "present": True, "hours": 8},
                {"worker_id": workers[1]["id"], "present": True, "hours": 7},
                {"worker_id": workers[2]["id"], "present": False, "absence_reason": "отпуск"},
            ]}).raise_for_status()

            def workbook(endpoint="shift.xlsx"):
                response = pro.get(path + "/" + endpoint).raise_for_status()
                return load_workbook(BytesIO(response.content), data_only=True)

            empty = workbook().active
            empty_values = [c.value for row in empty for c in row if c.value is not None]
            s.eq("пустая смена: заголовок сохранён", empty["C1"].value,
                 "ОТЧЁТ О ВЫПОЛНЕННЫХ РАБОТАХ ЗА СМЕНУ")
            s.check("пустая смена: строка под заголовком отсутствует", empty["C2"].value is None)
            s.check("пустая смена: объект указан в шапке", empty["A3"].value == "Объект" and bool(empty["C3"].value))
            s.check("перекличка видна в Excel без работ", all(w["full_name"] in empty_values for w in workers[:2]))
            s.check("отсутствующий не попадает в список", workers[2]["full_name"] not in empty_values)
            s.check("часы переклички входят в сумму смены", 15 in empty_values)

            wt = next(w for w in pro.get("/api/refs/work-types").raise_for_status().json()["items"]
                      if not w.get("is_shop") and not w.get("is_rebar"))
            for i in range(12):
                result = pro.post(path + "/work-items", json={"work_type_id": wt["id"], "volume": 1,
                    "workers": [{"worker_id": workers[0]["id"], "hours": 3}] if i == 0 else []})
                result.raise_for_status()
                if i == 0:
                    ws = workbook().active
                    rows = list(ws.values)
                    header = next(row for row in rows if "Список рабочих" in row)
                    col = header.index("Список рабочих")
                    s.eq("одна работа: столбцы матрицы", list(header[col:col + 4]),
                         ["Список рабочих", None, "1", "К-во отработанных часов"])
                    row = next(row for row in rows if row[col] == workers[0]["full_name"])
                    s.eq("одна работа: часы и итог", [row[col + 2], row[col + 3]], [3, 3])
                    work_row = rows[rows.index(header) + 1]
                    s.check("работа и первый рабочий на одной строке", bool(work_row[col]))
                    s.eq("номер и работа расположены слева", header[:5],
                         ("№ п/п", "Наименование вида строительных работ, оси, отметки",
                          None, "Ед. изм.", "Итого выполнено"))
                    totals = result.json()["totals"]
                    s.eq("API различает нормо-часы, матрицу и табель",
                         [totals[key] for key in ("work_hours", "matrix_hours", "timesheet_hours")], [0, 3, 15])
                    work = result.json()["work_items"][0]
                    s.eq("объём под заголовком", work_row[header.index("Итого выполнено")], 1)
                    s.eq("единица под заголовком", work_row[header.index("Ед. изм.")], work["unit"])

                    # Сравниваем реальные метрики текста с шириной Excel, независимо от
                    # используемого генератором расчёта. Проверка защищает от обрезания ФИО.
                    font_dir = Path('/usr/share/fonts/truetype/liberation')
                    regular = font_dir / 'LiberationSans-Regular.ttf'
                    if regular.exists():
                        name_cell = next(c for row in ws for c in row if c.value == workers[0]["full_name"])
                        font = ImageFont.truetype(str(regular), round(name_cell.font.sz * 4))
                        zero = ImageFont.truetype(str(regular), 40).getlength('0')
                        need = font.getlength(name_cell.value) / zero
                        width = sum(ws.column_dimensions[get_column_letter(i)].width
                                    for i in (name_cell.column, name_cell.column + 1))
                        s.check("ФИО помещается в столбец", need + 0.8 <= width,
                                f"текст {need:.1f}, ширина {width:.1f}")
            item_id = result.json()["work_items"][0]["id"]
            material_type = pro.get("/api/refs/material-types").raise_for_status().json()["items"][0]
            pro.post(path + "/materials", json={"work_item_id": item_id, "material_type_id": material_type["id"],
                                                "quantity": 5, "note": "тест материала"}).raise_for_status()

            for endpoint in ("shift.xlsx", "full.xlsx"):
                ws = workbook(endpoint).active
                s.eq(f"{endpoint}: заголовок сохранён", ws["C1"].value,
                     "ОТЧЁТ О ВЫПОЛНЕННЫХ РАБОТАХ ЗА СМЕНУ")
                s.check(f"{endpoint}: строка под заголовком отсутствует", ws["C2"].value is None)
                s.check(f"{endpoint}: объект указан в шапке", ws["A3"].value == "Объект" and bool(ws["C3"].value))
                rows = list(ws.values)
                header = next(row for row in rows if "Список рабочих" in row)
                col = header.index("Список рабочих")
                s.eq(f"{endpoint}: заголовки матрицы", list(header[col:col + 15]),
                     ["Список рабочих", None] + [str(i) for i in range(1, 13)] + ["К-во отработанных часов"])
                work_row = rows[rows.index(header) + 1]
                s.eq(f"{endpoint}: объём и единица под своими заголовками",
                     [work_row[header.index("Итого выполнено")], work_row[header.index("Ед. изм.")]],
                     [1, work["unit"]])
                s.check(f"{endpoint}: столбцы удалены", "Специальность рабочих" not in header and "Примечания" not in header)
                row = next(row for row in rows if row[col] == workers[0]["full_name"])
                s.eq(f"{endpoint}: часы привязаны к работе и итог", [row[col + 2], row[col + 14]], [3, 3])
                row = next(row for row in rows if row[col] == workers[1]["full_name"])
                s.check(f"{endpoint}: вышедший без привязки присутствует", all(v is None for v in row[col + 2:col + 14]))
                material_row = next(row for row in rows if any("тест материала" in str(v) for v in row))
                s.check(f"{endpoint}: материал не перекрывает список рабочих",
                        any("тест материала" in str(v) for v in material_row[:col]) and bool(material_row[col]))
                values = [str(v) for row in rows for v in row if v is not None]
                s.check(f"{endpoint}: в сводке фактические часы исполнителей и табеля",
                        any("часы исполнителей) — 3.0 ч; табель / по карнету — 15.0 ч" in v for v in values))
                s.check(f"{endpoint}: материал сохранён", any("тест материала" in v for v in values))

            html = pro.get(path + "/print").raise_for_status().text
            s.check("печать: заголовок и логотип сохранены", "ОТЧЁТ О ВЫПОЛНЕННЫХ РАБОТАХ ЗА СМЕНУ" in html
                    and 'class="logo"' in html)
            s.check("печать: удалён подзаголовок, объект сохранён",
                    '<div class="sub">' not in html and "Объект" in html and escape(str(empty["C3"].value)) in html)
            s.check("печать: фактические часы исполнителей без нормо-часов",
                    "часы исполнителей) — 3.0 ч; табель / по карнету — 15.0 ч" in html)
            parser = Tables()
            parser.feed(html)
            table = next(t for t in parser.tables if any(
                cell[1] == "Список рабочих" for row in t for cell in row))
            header_row = next(i for i, row in enumerate(table) if any(c[1] == "Список рабочих" for c in row))
            sheet = workbook().active
            sheet_header = next(c.row for row in sheet for c in row if c.value == "Список рабочих")
            merged = {r.start_cell.coordinate: r.max_col - r.min_col + 1 for r in sheet.merged_cells.ranges}
            expected = [
                [[merged.get(c.coordinate, 1), "" if c.value is None else str(c.value)]
                 for c in row if not isinstance(c, MergedCell)]
                for row in sheet.iter_rows(min_row=sheet_header, max_row=sheet_header + len(table) - header_row - 1)
            ]
            s.eq("печать совпадает с Excel: заголовки, детали, рабочие, часы и объединения",
                 table[header_row:], expected)
            s.check("печать: вышедшие рабочие присутствуют", all(w["full_name"] in html for w in workers[:2]))
        finally:
            admin.delete(path).raise_for_status()


if __name__ == "__main__":
    sys.exit(run(Suite("s32_shift_workers", "Рабочие в форме смены"), body))
