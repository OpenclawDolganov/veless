"""Validate and preview a workbook scoped to one drawing album."""
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from sqlalchemy import select

from ..models import AlbumMaterialItem, AlbumWorkItem, Unit
from .site_catalog import ENTRIES, new_reference, normalize

SHEETS = {"Работы": "works", "Материалы": "materials"}
HEADERS = ("Код", "Наименование", "Единица", "План", "Примечание", "Шифр альбома")
MAX_BYTES = 12 * 1024 * 1024
MAX_ROWS = 5000


def template():
    book = Workbook()
    book.remove(book.active)
    for title in SHEETS:
        ws = book.create_sheet(title)
        ws.append(HEADERS)
        ws.freeze_panes = "A2"
        for column, width in zip("ABCDEF", (20, 52, 14, 15, 38, 23)):
            ws.column_dimensions[column].width = width
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def read_upload(file):
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(422, "Выберите файл .xlsx")
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Файл больше 12 МБ")
    return data


def prepare(db, album, data, update):
    try:
        with ZipFile(BytesIO(data)) as archive:
            if sum(x.file_size for x in archive.infolist()) > 64 * 1024 * 1024:
                raise HTTPException(413, "Книга Excel слишком большая")
        book = load_workbook(BytesIO(data), read_only=True, keep_links=False)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "Не удалось прочитать книгу .xlsx") from exc
    rows, issues, states = [], [], []
    unit_key = lambda value: normalize(value).replace("³", "3").replace("²", "2")
    units = {}
    for unit in db.scalars(select(Unit).where(Unit.is_active.is_(True))):
        for key in {unit_key(unit.name), unit_key(unit.code)} - {""}:
            units.setdefault(key, set()).add(unit.id)
    counts = dict(create=0, update=0, skip=0, new_refs=0)
    try:
        if not set(book.sheetnames).intersection(SHEETS):
            raise HTTPException(422, "Добавьте хотя бы один лист: «Работы» или «Материалы»")
        for sheet, kind in SHEETS.items():
            if sheet not in book:
                continue
            data_rows = book[sheet].iter_rows(max_col=len(HEADERS))
            headers = tuple(c.value for c in next(data_rows, ()))
            if headers not in (HEADERS, HEADERS[:-1] + (None,)):
                issues.append({"sheet": sheet, "row": 1, "error": "Используйте заголовки шаблона"})
                continue
            ref, _, _, plan, column = ENTRIES[kind]
            names, codes = {}, {}
            for obj in db.scalars(select(ref)):
                for key, index in ((normalize(obj.name), names), (normalize(obj.code), codes)):
                    if key:
                        index.setdefault(key, []).append(obj)
            plans = {getattr(x, column.key): x for x in db.scalars(
                select(plan).where(plan.album_id == album.id))}
            seen, seen_names, seen_codes = set(), set(), set()
            field = "planned_volume" if kind == "works" else "planned_quantity"
            for number, cells in enumerate(data_rows, 2):
                if number > MAX_ROWS + 1:
                    raise HTTPException(413, f"На листе «{sheet}» больше {MAX_ROWS} строк")
                code, name, unit, amount, note, album_code = (c.value for c in cells)
                if all(c.value in (None, "") for c in cells):
                    continue
                try:
                    if any(c.data_type == "f" for c in cells):
                        raise ValueError("Замените формулу значением")
                    code, name, note = (str(x).strip() if x is not None else "" for x in (code, name, note))
                    if len(code) > 32 or len(name) > 255 or len(note) > 2000:
                        raise ValueError("Слишком длинный код, наименование или примечание")
                    if not code and not name:
                        raise ValueError("Укажите код или наименование")
                    if album_code and normalize(album_code) not in {
                        normalize(x) for x in [album.code, *(album.former_codes or [])]
                    }:
                        raise ValueError("Шифр не соответствует открытому альбому")
                    candidates = codes.get(normalize(code), []) if code else names.get(normalize(name), [])
                    if len(candidates) > 1:
                        raise ValueError("Справочник содержит несколько совпадений")
                    obj = candidates[0] if candidates else None
                    named = names.get(normalize(name), [])
                    if code and ((obj and name and normalize(obj.name) != normalize(name)) or (not obj and named)):
                        raise ValueError("Код и наименование не совпадают со справочником")
                    if obj and (not obj.is_active or getattr(obj, "is_shop", False)):
                        raise ValueError("Позиция неактивна или формируется из журнала цеха")
                    if not obj and not name:
                        raise ValueError("Для новой позиции требуется наименование")
                    unit_ids = units.get(unit_key(unit), set())
                    if len(unit_ids) != 1:
                        raise ValueError("Укажите однозначную единицу из справочника")
                    unit_id = next(iter(unit_ids))
                    if obj and obj.unit_id != unit_id:
                        raise ValueError("Единица не совпадает со справочником")
                    try:
                        qty = float(str(amount).replace(" ", "").replace(",", "."))
                    except ValueError:
                        raise ValueError("План должен быть числом") from None
                    if not isfinite(qty) or qty < 0:
                        raise ValueError("План должен быть конечным неотрицательным числом")
                    key = obj.id if obj else normalize(name)
                    if key in seen or (not obj and normalize(code) in seen_codes) or (
                        not obj and normalize(name) in seen_names
                    ):
                        raise ValueError("Повтор позиции в файле")
                    seen.add(key)
                    if not obj:
                        seen_names.add(normalize(name))
                        if code:
                            seen_codes.add(normalize(code))
                    current = plans.get(obj.id) if obj else None
                    if current and current.unit_id not in (None, unit_id):
                        raise ValueError("Единица не совпадает с ранее сохранённой плановой позицией")
                    if current and kind == "works" and not current.is_active:
                        raise ValueError("Позиция ВОР неактивна, сначала восстановите её в карточке альбома")
                    before = getattr(current, field) if current else None
                    action = "create" if not current else (
                        "update" if update and (before != qty or (current.note or "") != note) else "skip"
                    )
                    rows.append(dict(kind=kind, sheet=sheet, row=number, name=obj.name if obj else name,
                                     code=code, unit=str(unit), unit_id=unit_id, quantity=qty,
                                     before=before, note=note, ref_id=obj.id if obj else None, action=action))
                    states.append([current.note, getattr(current, "is_active", True)] if current else None)
                    counts[action] += 1
                    counts["new_refs"] += not obj
                except ValueError as exc:
                    issues.append({"sheet": sheet, "row": number, "error": str(exc)})
    except (OSError, SyntaxError) as exc:
        raise HTTPException(422, "Не удалось прочитать строки книги") from exc
    finally:
        book.close()
    if not rows and not issues:
        issues.append({"sheet": "", "row": 0, "error": "В книге нет позиций"})
    token = sha256(json.dumps([album.id, album.code, sha256(data).hexdigest(),
                               update, rows, issues, states], sort_keys=True).encode()).hexdigest()
    return dict(rows=rows, issues=issues, counts=counts, token=token, can_apply=bool(rows and not issues))


def apply(db, album, preview):
    for row in preview["rows"]:
        if row["action"] == "skip":
            continue
        works = row["kind"] == "works"
        ref_id = row["ref_id"] or new_reference(
            db, row["kind"], row["name"], row["unit_id"], row["code"] or None
        ).id
        if works:
            item = db.scalar(select(AlbumWorkItem).where(
                AlbumWorkItem.album_id == album.id, AlbumWorkItem.work_type_id == ref_id))
            if not item:
                item = AlbumWorkItem(album_id=album.id, work_type_id=ref_id, unit_id=row["unit_id"])
                db.add(item)
            item.planned_volume = row["quantity"]
        else:
            item = db.get(AlbumMaterialItem, (album.id, ref_id))
            if not item:
                item = AlbumMaterialItem(album_id=album.id, material_id=ref_id, unit_id=row["unit_id"])
                db.add(item)
            item.planned_quantity = row["quantity"]
        item.note = row["note"] or None
