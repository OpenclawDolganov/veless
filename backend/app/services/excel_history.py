"""Read the construction workbooks without guessing their location or missing values."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
from sqlalchemy import select

from ..models import DrawingAlbum, ExcelHistoryBatch, ExcelHistoryRow, ShopRecord, WorkFact, WorkType
from .rebar import normalize_album_code
from .work_location import place_path


@dataclass(frozen=True)
class Sheet:
    name: str
    fields: dict[str, str]
    identity: tuple[str, ...]
    amount: str
    plan: bool = False
    optional: tuple[tuple[str, str], ...] = ()


CONCRETE = dict(construct="Конструктив", position="Позиция", work="Работа",
                grade="Класс", axis="Ось", level="Отметка")
REBAR = dict(construct="Конструктив", position="Позиция", element="Элемент",
             diameter="Ø, мм", grade="Марка стали")
C_KEY = ("position", "work", "grade")
R_KEY = ("construct", "element", "position", "diameter", "grade")
BOOKS = {
    "concrete": {
        "concrete_plan": Sheet("Свод", dict(code="Раздел", **CONCRETE, plan="Проект_м3",
                                           declared="Выполнение_м3"), C_KEY, "plan", True),
        "concrete_fact": Sheet("Факт", dict(code="Раздел", **CONCRETE, day="Дата", shift="День/ночь",
                                           volume="м3 по РД", delivery="м3 по накладным",
                                           foreman="Прораб", note="Примечание"), C_KEY, "volume",
                               optional=(("delivery_grade", "Класс_накл"), ("tickets", "Номера паспортов"))),
    },
    "rebar": {
        "rebar_plan": Sheet("Свод", dict(code="РД", **REBAR, length="Длина поз., м",
                                        plan="ВЕС ИТОГО ПО РД, кг", calculated="ВЕС ВСЕГО, кг",
                                        installed="Смонтировано, кг", made="Изготовлено, кг"), R_KEY, "plan", True,
                            optional=(("weight_per_meter", "Вес 1 м, кг"), ("bar_count", "Кол-во поз., шт"),
                                      ("assembly_count", "Кол-во констр., шт"))),
        "rebar_install": Sheet("Ежедневный отчет", dict(code="Подпункт КЖ", **{
            **REBAR, "element": "Элемент конструктива", "position": "Позиция Арматуры"},
            day="Дата", shift="День/Ночь", length="Длина поз, м", quantity="Кол-во по позициям",
            mass="Итоговая Масса, кг", foreman="Прораб", note="Примечание"), R_KEY, "mass"),
        "rebar_shop": Sheet("Цех", dict(code="Раздел КЖ", **{
            **REBAR, "element": "Элемент конструктива", "position": "Позиция Арматуры"},
            day="Дата", length="Длина детали, м", quantity="Кол-во, шт",
            mass="Итоговая Масса, кг"), R_KEY, "mass"),
    },
}

NUMBERS = {"weight_per_meter", "bar_count", "assembly_count", "diameter", "length", "plan", "calculated", "declared", "installed", "made",
           "volume", "delivery", "mass", "quantity"}
PLAN_BY_FACT = {"concrete_fact": "concrete_plan", "rebar_install": "rebar_plan",
                "rebar_shop": "rebar_plan"}


def clean(value):
    return " ".join(str(value if value is not None else "").split())


def norm(value):
    return clean(value).casefold().replace("ё", "е")


def number(value):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not isfinite(value):
        return None
    return float(value)


def code_key(value):
    return normalize_album_code(clean(value))


def identity(values, fields):
    return tuple(values[k] if k in NUMBERS else norm(values[k]) for k in fields)


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def read_book(data, kind):
    expected = BOOKS[kind]
    try:
        with ZipFile(BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 100 * 1024 * 1024:
                raise ValueError("слишком большой размер распакованной книги")
        wb = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except Exception as e:
        raise HTTPException(422, "Не удалось открыть книгу XLSX допустимого размера") from e
    result = {}
    try:
        sheets = {norm(s.title): s for s in wb}
        for stream, spec in expected.items():
            ws = sheets.get(norm(spec.name))
            if ws is None:
                raise HTTPException(422, f"Нет листа «{spec.name}»")
            if (ws.max_row or 0) > 20000 or (ws.max_column or 0) > 100:
                raise HTTPException(422, f"Лист «{spec.name}» превышает ограничения импорта")
            rows = enumerate(ws.iter_rows(max_col=100, values_only=True), start=1)
            headers = {}
            for i, row in rows:
                if i > 5:
                    break
                headers = {norm(value): index for index, value in enumerate(row) if value is not None}
                if all(norm(label) in headers for label in spec.fields.values()):
                    break
            else:
                headers = {}
            if not all(norm(label) in headers for label in spec.fields.values()):
                raise HTTPException(422, f"Не найдены колонки формата отчёта на листе «{spec.name}»")
            columns = {key: headers[norm(label)] for key, label in spec.fields.items()}
            columns.update({key: headers[norm(label)] for key, label in spec.optional if norm(label) in headers})
            output = []
            for row_no, row in rows:
                if row_no > 20000:
                    raise HTTPException(422, f"Слишком много строк на листе «{spec.name}»")
                raw = {key: row[index] for key, index in columns.items()}
                if not any(value not in (None, "") for value in raw.values()):
                    continue
                if not spec.plan and not any(v not in (None, "") for k, v in raw.items() if k != "day"):
                    continue
                if spec.plan and not any(raw.get(k) for k in ("code", "position", "construct")):
                    continue
                values = {k: number(v) if k in NUMBERS else clean(v) for k, v in raw.items()}
                day = raw.get("day")
                values["day"] = (day.date() if isinstance(day, datetime) else day).isoformat() if isinstance(day, date) else None
                if "grade" in values and kind == "rebar":
                    values["grade"] = values["grade"].upper().replace("A", "А")
                output.append(dict(stream=stream, sheet=ws.title, row_no=row_no, values=values,
                                   blank_amount=raw[spec.amount] in (None, "")))
            result[stream] = output
    except HTTPException:
        raise
    except (ValueError, TypeError, KeyError, OSError) as e:
        raise HTTPException(422, "Лист книги повреждён или не соответствует формату XLSX") from e
    finally:
        wb.close()
    return result


def active_branch(album):
    section = album.section
    if not album.is_active or not section or not section.is_active or section.site_id != album.site_id:
        return False
    zone = section.zone
    seen = set()
    while zone:
        if zone.id in seen or not zone.is_active or zone.site_id != album.site_id:
            return False
        seen.add(zone.id)
        zone = zone.parent
    return True


def album_index(albums):
    by_code = defaultdict(set)
    for a in albums:
        for code in [a.code, *(a.former_codes or [])]:
            if norm_code := code_key(code):
                by_code[norm_code].add(a.id)
    return by_code


def prepare(db, site_id, kind, data):
    specs = BOOKS[kind]
    parsed = read_book(data, kind)
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum).where(DrawingAlbum.site_id == site_id))}
    aliases = album_index(albums.values())
    issues = []
    candidates = {}
    accepted = []
    plan = defaultdict(list)
    stats = {}
    unmapped = Counter()

    def issue(row, message):
        issues.append({k: row[k] for k in ("stream", "sheet", "row_no")} | {
            "code": row["values"]["code"], "position": row["values"]["position"], "message": message,
        })

    for stream, spec in specs.items():
        options = []
        raw = parsed[stream]
        stats[stream] = {"read": len(raw), "raw_amount": round(sum(r["values"][spec.amount] or 0 for r in raw), 3)}
        for row in raw:
            v = row["values"]
            targets = aliases.get(code_key(v["code"]), set())
            if len(targets) != 1:
                if v["code"]:
                    unmapped[(v["code"], "ambiguous" if targets else "missing")] += 1
                issue(row, "Несколько альбомов с этим шифром" if targets else
                      "Шифр не найден в дереве объекта" if v["code"] else "Шифр альбома не указан")
                continue
            aid = next(iter(targets))
            if not active_branch(albums[aid]):
                unmapped[(v["code"], "inactive")] += 1
                issue(row, "У альбома нет действующей ветки с секцией")
                continue
            amount = v[spec.amount]
            if ((amount is None and not (spec.plan and row["blank_amount"])) or
                (amount is not None and amount < 0) or (not spec.plan and not v["day"])):
                issue(row, "Нет корректной даты или числового объёма / массы")
                continue
            required = tuple(k for k in spec.identity if k != "element")
            if kind == "concrete" and not spec.plan and v["construct"]:
                # A dated volume with its own construction can be retained even without a plan key.
                required = ()
            if not all(x not in ("", None) for x in identity(v, required)):
                issue(row, "Недостаточно полей для однозначной позиции")
                continue
            row["album_id"] = aid
            options.append(row)
        # Formula totals are derived data; they do not identify duplicate positions.
        if spec.plan:
            suffix = ("construct", "axis", "level") if kind == "concrete" else ("length",)
            keys = [identity(r["values"], (*spec.identity, *suffix)) for r in options]
            signatures = [fingerprint([r["album_id"], key]) for r, key in zip(options, keys)]
        else:
            signatures = [fingerprint([r["album_id"], {k: norm(v) if isinstance(v, str) else v
                                                      for k, v in r["values"].items() if k != "code"}])
                          for r in options]
        duplicates = Counter(signatures)
        for row, signature in zip(options, signatures):
            if duplicates[signature] > 1:
                if spec.plan:
                    row["duplicate"] = True
                    plan[(row["album_id"], identity(row["values"], spec.identity))].append(row)
                issue(row, "Повторяющаяся строка: проверьте, какие записи нужно сохранить")
            elif spec.plan:
                plan[(row["album_id"], identity(row["values"], spec.identity))].append(row)
                accepted.append(row)
            else:
                candidates.setdefault(stream, []).append(row)
    for stream, rows in candidates.items():
        spec = specs[stream]
        for row in rows:
            v = row["values"]
            matches = plan[(row["album_id"], identity(v, spec.identity))]
            if len(matches) > 1:
                fields = ("construct", "axis", "level") if kind == "concrete" else ("length",)
                fields = tuple(f for f in fields if v.get(f) not in (None, ""))
                matches = [r for r in matches if all(
                    r["values"][f] in (None, "") or identity(v, (f,)) == identity(r["values"], (f,))
                    for f in fields)]
            if (not matches and not v["construct"]) or len(matches) > 1 or (
                matches and matches[0].get("duplicate")
            ):
                issue(row, "Несколько подходящих позиций в «Своде»" if matches else
                      "Нет позиции «Свода» и собственного конструктива")
                continue
            # Concrete's workbook key does not include axes, levels or the construction label.
            # If there is no matching plan row, keep the dated operation under its own label.
            row["plan_row"] = matches[0]["row_no"] if matches else None
            accepted.append(row)
    edition = db.scalar(select(ExcelHistoryBatch).where(ExcelHistoryBatch.site_id == site_id,
                                                         ExcelHistoryBatch.kind == kind))
    branches = {aid: place_path(a.section, a) for aid, a in albums.items() if active_branch(a)}
    skips = web_activity(db, site_id, albums)
    previous = list(db.scalars(select(ExcelHistoryRow).where(ExcelHistoryRow.batch_id == edition.id))) if edition else []
    from .excel_corrections import snapshot, source_key
    corrections = {source_key(r.album_id, r.stream, r.row_no, (r.original_values or snapshot(r))["details"]): r
                   for r in previous if r.original_values or r.is_excluded}
    carried = []
    for row in accepted:
        key = source_key(row["album_id"], row["stream"], row["row_no"], row["values"])
        if old := corrections.get(key):
            row["correction"] = {"original": old.original_values, "effective": snapshot(old)}
            carried.append(key)

    overlaps = Counter()
    group_totals = defaultdict(float)
    mapping = Counter()
    overlap_amounts = defaultdict(float)
    excluded_by_web = []
    for row in accepted:
        stream, v, aid = row["stream"], row["values"], row["album_id"]
        amount = v[specs[stream].amount] or 0
        stats[stream]["accepted"] = stats[stream].get("accepted", 0) + 1
        if specs[stream].plan and v["plan"] is None:
            stats[stream]["missing_plan"] = stats[stream].get("missing_plan", 0) + 1
        if not specs[stream].plan and row["plan_row"] is None:
            stats[stream]["without_plan_row"] = stats[stream].get("without_plan_row", 0) + 1
        if v["day"] and overlaps_web(skips, stream, date.fromisoformat(v["day"]), albums[aid]):
            overlaps[stream] += 1
            overlap_amounts[stream] += amount
            excluded_by_web.append((stream, row["row_no"]))
        group_totals[(aid, stream, v["day"][:7] if v["day"] else "")] += amount
        mapping[(v["code"], aid)] += 1
    for stream, st in stats.items():
        st["accepted"] = st.get("accepted", 0)
        st["web_overlap"] = overlaps[stream]
        st["overlap_amount"] = round(overlap_amounts[stream], 3)
        st["amount"] = round(sum(v for (_, s, _), v in group_totals.items() if s == stream), 3)
        days = [r["values"]["day"] for r in parsed[stream] if r["values"]["day"]]
        st["first_day"], st["last_day"] = (min(days), max(days)) if days else (None, None)
    declared = {}
    for stream, field, plan_stream in (
        ("concrete_fact", "declared", "concrete_plan"),
        ("rebar_install", "installed", "rebar_plan"),
        ("rebar_shop", "made", "rebar_plan"),
    ):
        if plan_stream in parsed:
            declared[stream] = round(sum(r["values"][field] or 0 for r in parsed[plan_stream]), 3)
    def signature(aid, stream, values):
        return fingerprint([aid, stream, {k: v for k, v in values.items() if k != "plan_row"}])

    before = Counter(signature(r.album_id, r.stream, (r.original_values or snapshot(r))["details"]) for r in previous)
    after = Counter(signature(r["album_id"], r["stream"], r["values"]) for r in accepted)
    checksum = sha256(data).hexdigest()
    # Include even unmatched corrections in the token: replacing an edition
    # must not race with a user editing a row that no longer appears in it.
    unmatched_keys = corrections.keys() - set(carried)
    unmatched = [{
        "row_id": corrections[key].id, "album_id": corrections[key].album_id,
        "stream": corrections[key].stream, "sheet": corrections[key].sheet,
        "row_no": corrections[key].row_no, "original": corrections[key].original_values,
        "effective": snapshot(corrections[key]),
    } for key in sorted(unmatched_keys)]
    token = fingerprint([site_id, kind, checksum, edition.revision if edition else 0,
                         [(aid, albums[aid].section_id, albums[aid].name, branches[aid])
                          for aid in sorted({r["album_id"] for r in accepted})],
                         accepted, issues, excluded_by_web, unmatched])
    unchanged = bool(edition and edition.digest == checksum and edition.issues == issues and before == after and
                     {(r.album_id, r.stream, r.row_no, (r.original_values or snapshot(r))["details"].get("plan_row")) for r in previous} ==
                     {(r["album_id"], r["stream"], r["row_no"], r.get("plan_row")) for r in accepted})
    summary = {
        "token": token, "streams": stats, "issues": issues, "unchanged": unchanged,
        "previous": edition.revision if edition else None, "previous_rows": len(previous),
        "carried_corrections": len(carried), "not_carried_corrections": len(unmatched),
        "unmatched_corrections": unmatched,
        "added": sum((after - before).values()), "removed": sum((before - after).values()),
        "declared": declared,
        "mapping": [{"code": code, "album_id": aid, "album": albums[aid].code,
                     "name": albums[aid].name, "path": branches[aid], "rows": count,
                     "former": code_key(code) != code_key(albums[aid].code)}
                    for (code, aid), count in sorted(mapping.items())],
        "can_apply": all(st["accepted"] > 0 or (not specs[stream].plan and not st["read"])
                         for stream, st in stats.items()),
        "unmapped": [{"code": code, "reason": reason, "rows": count}
                     for (code, reason), count in sorted(unmapped.items())],
        "groups": [{"album_id": a, "path": branches[a], "stream": s, "month": m,
                    "amount": round(v, 3)} for (a, s, m), v in sorted(group_totals.items())],
    }
    return summary, accepted, edition, checksum


def web_activity(db, site_id, albums, streams=None):
    """Native facts win a location/day overlap; do not add both sources."""
    activity = defaultdict(set)
    for stream, query in (
        ("concrete_fact", select(WorkFact.fact_date, WorkFact.album_id, WorkFact.section_id, WorkFact.zone_id)
         .join(WorkType, WorkType.id == WorkFact.work_type_id).where(WorkType.is_concrete.is_(True),
                                                                   WorkFact.volume != 0)),
    ):
        if streams is not None and stream not in streams:
            continue
        for day, aid, sid, zid in db.execute(query.where(WorkFact.site_id == site_id).distinct()):
            activity[(stream, day)].add((aid, sid, zid))
    if streams is None or "rebar_install" in streams:
        from .rebar import native_install_events
        for site, day, sid, zid, _, aid, _, weight, _ in native_install_events(db):
            if site == site_id and weight:
                activity["rebar_install", day].add((aid, sid, zid))
    if not albums or (streams is not None and "rebar_shop" not in streams):
        return activity
    all_albums = {a.id: a for a in db.scalars(select(DrawingAlbum))}
    aliases = album_index(all_albums.values())
    from ..models import RebarPosition

    for day, aid, code in db.execute(
        select(ShopRecord.record_date, RebarPosition.album_id, ShopRecord.album_code)
        .outerjoin(RebarPosition, RebarPosition.id == ShopRecord.position_id)
        .where(ShopRecord.weight != 0).distinct()
    ):
        ids = {aid} if aid else aliases.get(code_key(code), set())
        if ids:
            for possible_id in ids & albums.keys():
                activity[("rebar_shop", day)].add((possible_id, None, None))
        else:
            activity[("rebar_shop", day)].add((None, None, None))
    return activity


def overlaps_web(activity, stream, day, album):
    zones = set()
    zone = album.section.zone
    while zone and zone.id not in zones:
        zones.add(zone.id)
        zone = zone.parent
    for aid, sid, zid in activity.get((stream, day), ()):
        if aid is not None:
            if aid == album.id:
                return True
        elif sid is not None:
            if sid == album.section_id:
                return True
        elif zid is None or zid in zones:
            return True
    return False


def add_history(stats, row, overlap, position):
    stream = row.stream
    if stream.endswith("_plan") and row.details.get("plan") is None:
        stats[stream + "_missing"] += 1
        return
    stats[stream] += row.amount
    if overlap:
        stats[stream + "_overlap"] += row.amount
    elif row.record_date and (position is None or position.details.get("plan") is None):
        stats[stream + "_without_plan"] += row.amount


def history_entries(db, site_id, albums, streams=None, start=None, end=None):
    """Read the current edition and apply the same dated overlap rule to every view."""
    by_id = {a.id: a for a in albums if active_branch(a)}
    if not by_id:
        return
    query = select(ExcelHistoryRow).where(ExcelHistoryRow.album_id.in_(by_id), ExcelHistoryRow.is_excluded.is_not(True))
    if streams is not None:
        query = query.where(ExcelHistoryRow.stream.in_(streams))
    if start:
        query = query.where(ExcelHistoryRow.record_date >= start)
    if end:
        query = query.where(ExcelHistoryRow.record_date <= end)
    rows = list(db.scalars(query.order_by(ExcelHistoryRow.id)))
    if not rows:
        return
    activity = web_activity(db, site_id, by_id, streams)
    positions = {(row.batch_id, row.row_no): row for row in rows if row.stream.endswith("_plan")}
    for row in rows:
        position = positions.get((row.batch_id, row.details.get("plan_row")))
        overlap = bool(row.record_date and overlaps_web(activity, row.stream, row.record_date, by_id[row.album_id]))
        at_album = overlap and any(aid == row.album_id for aid, _, _ in activity[(row.stream, row.record_date)])
        yield by_id[row.album_id], row, position, overlap, at_album


def history_totals(db, site_id, albums, constructions=None):
    """Rollups use current album parents, even after a move in the tree."""
    totals = defaultdict(lambda: defaultdict(float))
    from .album_pdf_plan import rows_by_album

    published = rows_by_album(db, [album.id for album in albums])
    scopes = {}
    for _, row, position, overlap, at_album in history_entries(db, site_id, albums):
        stats = totals[row.album_id]
        if row.album_id not in published or not row.stream.endswith("_plan"):
            # An Excel plan is journal evidence only once a PDF is published.
            add_history(stats, row, overlap, position if row.album_id not in published else None)
        if overlap and row.amount and not at_album:
            stats[row.stream + "_unallocated_overlap"] += row.amount
        if constructions is not None:
            kind = row.stream.split("_", 1)[0]
            details = position.details if position else row.details
            construct, mark = details["construct"], details["position" if kind == "concrete" else "element"]
            axis, level = (details["axis"], details["level"]) if kind == "concrete" else ("", "")
            key = (row.album_id, kind, norm(construct), norm(mark), norm(axis), norm(level))
            scope = scopes.setdefault(key, (construct, mark, axis, level, defaultdict(float)))
            add_history(scope[-1], row, overlap, position)
    if constructions is not None:
        for key, (construct, mark, axis, level, amounts) in sorted(scopes.items()):
            stats = {k: round(v, 3) for k, v in amounts.items()}
            for stream in PLAN_BY_FACT:
                if stream in stats:
                    stats[stream + "_total"] = round(stats[stream] - stats.get(stream + "_overlap", 0), 3)
            add_balances(stats, scoped=True)
            constructions.append({"id": key, "kind": key[1], "name": construct, "mark": mark,
                                  "axis": axis, "level": level, "stats": stats})
    return {aid: {stream: round(value, 3) for stream, value in stats.items()} for aid, stats in totals.items()}


def add_balances(stats, *, scoped=False):
    for stream in ("concrete_fact", "rebar_install"):
        plan = PLAN_BY_FACT[stream]
        if plan in stats and not stats.get(stream + "_unallocated_overlap") and not (
            scoped and stats.get(stream + "_overlap")
        ):
            # History without a known plan does not consume a different planned position.
            done = stats.get(stream + "_total", 0) - stats.get(stream + "_without_plan", 0)
            stats[stream + "_balance"] = round(stats[plan] - done, 3)


def rollup_history(items):
    if not any(x.get("has_history") for x in items):
        return None
    keys = set().union(*(x.keys() for x in items)) - {"has_history"}
    return {k: round(sum(x.get(k, 0) for x in items), 3) for k in keys} | {"has_history": True}


def tree_history(db, site_id, albums, constructions=None, *, include_native=False, pdf_stats=None):
    """Include native volumes separately, and exclude historical overlap from the total."""
    totals = history_totals(db, site_id, albums, constructions)
    from sqlalchemy import func
    from ..models import RebarPosition
    from .album_pdf_plan import rows_by_album

    published = rows_by_album(db, pdf_stats) if pdf_stats else {}
    if not totals and not include_native and not published:
        return {}

    ids = [a.id for a in albums if active_branch(a)
           or (include_native and a.is_active and a.section_id is None)]
    native = {
        "concrete_fact": select(WorkFact.album_id, func.sum(WorkFact.volume))
        .join(WorkType, WorkType.id == WorkFact.work_type_id)
        .where(WorkFact.site_id == site_id, WorkType.is_concrete.is_(True),
               WorkFact.album_id.in_(ids)).group_by(WorkFact.album_id),
        "rebar_shop": select(RebarPosition.album_id, func.sum(ShopRecord.weight))
        .join(ShopRecord, ShopRecord.position_id == RebarPosition.id)
        .where(RebarPosition.album_id.in_(ids)).group_by(RebarPosition.album_id),
    }
    result = {aid: dict(totals.get(aid, {}), has_history=aid in totals or aid in published) for aid in ids}
    for stream, q in native.items():
        by_album = dict(db.execute(q).all())
        for aid, stats in result.items():
            web = by_album.get(aid) or 0
            stats[stream + "_web"] = round(web, 3)
            stats[stream + "_total"] = round(web + stats.get(stream, 0) - stats.get(stream + "_overlap", 0), 3)
    from .rebar import native_install_events
    installed = defaultdict(float)
    for site, _, _, _, _, aid, _, weight, _ in native_install_events(db):
        if site == site_id:
            installed[aid] += weight
    for aid, stats in result.items():
        stats["rebar_install_web"] = round(installed[aid], 3)
        stats["rebar_install_total"] = round(installed[aid] + stats.get("rebar_install", 0)
                                              - stats.get("rebar_install_overlap", 0), 3)
        add_balances(stats)
        if aid in published:
            for stream, stem, plan_key, done_key in (
                ("concrete_fact", "concrete", "concrete_volume", "concrete_done_on_plan"),
                ("rebar_install", "rebar", "rebar_planned", "rebar_done_on_plan"),
            ):
                plan = pdf_stats[aid][plan_key]
                if plan:
                    stats[f"{stem}_plan"] = plan
                    if not stats.get(stream + "_unallocated_overlap"):
                        stats[stream + "_balance"] = round(plan - pdf_stats[aid][done_key], 3)
    return result


def workbook_entries(db, streams, *, start=None, end=None, album_id=None, section_id=None, zone_id=None):
    """Current visible rows, scoped by the album's current branch."""
    from .work_location import zone_branch
    ids = select(ExcelHistoryRow.album_id).where(ExcelHistoryRow.stream.in_(streams))
    if start:
        ids = ids.where(ExcelHistoryRow.record_date >= start)
    if end:
        ids = ids.where(ExcelHistoryRow.record_date <= end)
    query = select(DrawingAlbum).where(DrawingAlbum.id.in_(ids))
    if album_id:
        query = query.where(DrawingAlbum.id == int(album_id))
    if section_id:
        query = query.where(DrawingAlbum.section_id == int(section_id))
    if zone_id:
        from ..models import Section
        query = query.where(DrawingAlbum.section.has(Section.zone_id.in_(zone_branch(db, int(zone_id)))))
    by_site = defaultdict(list)
    for a in db.scalars(query):
        by_site[a.site_id].append(a)
    for site_id, albums in by_site.items():
        for album, row, _, overlap, _ in history_entries(db, site_id, albums, streams, start, end):
            if not overlap:
                yield album, row


def dated_work(db, start, end, **filters):
    """Read-only journal entries; never manufacture an operational fact or shift report."""
    for album, row in workbook_entries(db, tuple(PLAN_BY_FACT), start=start, end=end, **filters):
        v = row.details
        steel = row.stream != "concrete_fact"
        yield {"id": f"xlsx:{row.id}", "source": "Excel", "fact_date": row.record_date.isoformat(),
               "shift": v.get("shift"), "work_type_id": row.catalog.work_type_id if row.catalog else None,
               "work_type": ("Изготовление арматурных деталей" if row.stream == "rebar_shop" else
                             "Монтаж арматуры") if steel else v["work"],
               "volume": row.amount, "unit": "кг" if steel else "м3", "status": "история",
               "foreman": v.get("foreman"), "album_id": album.id, "album": album.code,
               "section_id": album.section_id, "section": album.section.name, "zone_id": album.section.zone_id,
               "work_place_path": place_path(album.section, album), "construction_name": v["construct"],
               "construction_designation": v["element" if steel else "position"], "stream": row.stream,
               "material": f"Арматура {v['grade']} Ø{v['diameter']:g}" if steel and v["diameter"] else
                           (v["grade"] if steel else f"Бетон {v['grade']}")}
