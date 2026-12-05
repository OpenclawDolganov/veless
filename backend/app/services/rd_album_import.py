"""Plan and apply a verified RD revision using the shared album catalog."""
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from math import isfinite
import re

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..models import (
    AlbumConstruction, AlbumMaterialItem, AlbumRdPublication, AlbumWorkItem, ConcreteStructure,
    DrawingAlbum, Material, MaterialType, RebarPosition, Unit, WorkType,
)
from ..rd import repository as rd
from ..rd.normalize import canon_cipher, canon_class, canon_mark
from .album_specialty_plan import plan_rows, unit_factor
from .catalog_identity import material_identity
from .excel_history import workbook_entries
from .rebar import ensure_rebar_material, normalize_album_code
from .site_catalog import new_reference, normalize
from .workbook_catalog import construction_mark

MATERIALS = "materials"
WORKS = "works"
PLAN_MODEL = {MATERIALS: AlbumMaterialItem, WORKS: AlbumWorkItem}
QUANTITY = {MATERIALS: "planned_quantity", WORKS: "planned_volume"}
REF_ID = {MATERIALS: "material_id", WORKS: "work_type_id"}
NUMBERED_SECTION = re.compile(r"секция\s+(\d+)", re.I)
CODE_TAIL = re.compile(r"(КЖ-\d+(?:\.\d+)?)(?:-РД)?$")


class ImportOptions(BaseModel):
    concrete_work_id: int | None = Field(default=None, gt=0)
    rebar_work_id: int | None = Field(default=None, gt=0)
    replace_existing: bool = False


class ConfirmImport(ImportOptions):
    token: str = Field(pattern=r"^[a-f0-9]{64}$")


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def scope_key(value):
    return normalize(canon_mark(construction_mark(value or "")))


def matching_codes(code):
    original = canon_cipher(str(code or "").replace("–", "-").replace("—", "-"))
    normalized = canon_cipher(normalize_album_code(code) or "")
    for candidate in (original, normalized):
        if match := CODE_TAIL.fullmatch(candidate):
            return {original, normalized, match[1]}
    return {original, normalized}


def candidates(db, site_id, cipher):
    full = canon_cipher(cipher)
    suffix = CODE_TAIL.search(full)
    aliases = {full, suffix[1]} if suffix else {full}
    return [
        album for album in db.scalars(select(DrawingAlbum).where(DrawingAlbum.site_id == site_id))
        if any(matching_codes(code) & aliases for code in [album.code, *(album.former_codes or [])])
    ]


def list_revisions(db, album):
    with rd.connection(initialized_rd()) as store:
        rows = store.execute("""
            SELECT r.id, r.filename, r.revision, r.status, d.cipher_norm
            FROM rd_revision r JOIN rd_document d ON d.id=r.document_id
            WHERE r.status IN ('review','committed') ORDER BY r.id DESC
        """).fetchall()
    allowed = {cipher for cipher in {row["cipher_norm"] for row in rows}
               if {a.id for a in candidates(db, album.site_id, cipher)} == {album.id}}
    return [dict(row) for row in rows if row["cipher_norm"] in allowed]


def initialized_rd():
    path = rd.root()
    rd.initialize(path)
    return path


def album_issue_rows(store, catalog, album, issue_id=None):
    rows = store.execute("""
        SELECT i.id, i.revision_id, i.code, i.sheet_no, i.pos, i.message, i.resolved,
               i.resolution_note, r.revision, d.cipher_norm
        FROM rd_issue i JOIN rd_revision r ON r.id=i.revision_id
        JOIN rd_document d ON d.id=r.document_id
        WHERE r.status='committed' AND i.severity='error' AND (? IS NULL OR i.id=?)
        ORDER BY i.resolved, r.id DESC, i.sheet_no, i.id
        """, (issue_id, issue_id)).fetchall()
    allowed = {cipher for cipher in {row["cipher_norm"] for row in rows}
               if {a.id for a in candidates(catalog, album.site_id, cipher)} == {album.id}}
    return [dict(row) for row in rows if row["cipher_norm"] in allowed]


def album_issues(catalog, album):
    with rd.connection(initialized_rd()) as store:
        return album_issue_rows(store, catalog, album)


def change_album_issue(catalog, album, issue_id, actor_id, *, note=None, close=False):
    with rd.connection(initialized_rd(), write=True) as store:
        rows = album_issue_rows(store, catalog, album, issue_id)
        if not rows:
            raise HTTPException(404, "Комментарий альбома не найден")
        row = rows[0]
        patch = {"resolution_note": row["resolution_note"] if close else note,
                 "resolved": 1 if close else row["resolved"]}
        before = {key: row[key] for key in patch}
        if before != patch:
            store.execute("UPDATE rd_issue SET resolution_note=?, resolved=? WHERE id=?",
                          (patch["resolution_note"], patch["resolved"], issue_id))
            rd.audit(store, row["revision_id"], actor_id,
                     "close_album_issue" if close else "edit_album_issue", issue_id, before, patch)
        return {**row, **patch}


def album_sketches(db, album_id):
    publication = db.get(AlbumRdPublication, album_id)
    if not publication:
        return []
    with rd.connection(initialized_rd()) as store:
        return [dict(row) for row in store.execute("""
            SELECT d.id, d.pos, d.variant_idx, s.sheet_no, s.title, r.revision
            FROM rd_detail d JOIN rd_detail_image i ON i.detail_id=d.id
            JOIN rd_sheet s ON s.id=d.sheet_id JOIN rd_revision r ON r.id=s.revision_id
            JOIN rd_document doc ON doc.id=r.document_id
            WHERE doc.cipher_norm=? AND r.file_sha256=? AND r.status='committed'
            ORDER BY s.page_index, d.id
            """, (publication.cipher_norm, publication.file_sha256))]


def source_snapshot(revision_id):
    # The archive is immutable after review. No PDF extraction runs in this request.
    with rd.connection(initialized_rd()) as store:
        record = rd.revision(store, revision_id)
        if not record:
            raise HTTPException(404, "Ревизия РД не найдена")
        if record["status"] != "committed":
            raise HTTPException(409, "Сначала примите все листы и завершите проверку РД")
        source = []
        stamp_section = None
        for sheet in rd.sheets(store, revision_id):
            if sheet["sheet_no"] > 0 and stamp_section is None:
                stamp_section = json.loads(sheet["stamp_json"]).get("section")
            for table in rd.sheet_tables(store, sheet["id"]):
                source.extend((sheet["sheet_no"], table["kind"], row) for row in table["rows"])
        return dict(record, stamp_section=stamp_section), source


def units_match(unit, family):
    if family == "count":
        return 1 if unit and normalize(unit.name).rstrip(".") in ("шт", "штучная") else None
    return unit_factor(unit, family)


def integer_or_none(value):
    return int(value) if value and str(value).isdecimal() else None


def before(item, kind):
    if not item:
        return None
    return {
        "id": item.id, "ref_id": getattr(item, REF_ID[kind]), "unit_id": item.unit_id,
        "scope_id": item.construction_id, "quantity": str(getattr(item, QUANTITY[kind])),
        "note": item.note, "active": getattr(item, "is_active", True),
    }


def normalized_quantity(value):
    amount = Decimal(value)
    if amount < 0 or not isfinite(float(amount)) or amount > Decimal("1e12"):
        raise HTTPException(422, "Некорректное проектное количество в РД")
    return amount


def source_rows(source):
    construction = {}
    rows = {}
    excluded = Counter()
    blocked_marks = {(sheet, kind, row["pos"]) for sheet, kind, row in source
                     if row["uncertain"] or row["length_variable"]}

    def add(family, scope, name, value, unit, row, note=None, steel=None):
        if value is None:
            excluded["missing_amount"] += 1
            return
        amount = normalized_quantity(value)
        key = (family, scope, material_identity(name))
        output = rows.setdefault(key, {
            "family": family, "scope": scope, "name": name, "amount": Decimal(0), "unit": unit,
            "steel": steel, "notes": set(), "source_ids": [],
        })
        output["amount"] += amount
        output["source_ids"].append(row["id"])
        if note:
            output["notes"].add(note)

    for sheet, kind, row in source:
        pos, parent = row["pos"], row["parent_pos"]
        if not row["verified"] or (sheet, kind, pos) in blocked_marks or (sheet, kind, parent) in blocked_marks:
            excluded["uncertain"] += 1
            continue
        if kind == "spec_concrete":
            key = scope_key(pos)
            name = re.split(r"\s*Бетон", row["name"], 1, flags=re.I)[0].strip() or pos
            construction.setdefault(key, {"designation": pos, "name": name})
            if row["concrete_class"]:
                add("concrete", key, f"Бетон {row['concrete_class']}", row["volume_m3"], "м3",
                    row, row["concrete_grade"])
            else:
                excluded["missing_material"] += 1
        elif kind == "spec_rebar":
            scope = row["element_mark"]
            key = scope_key(scope)
            if scope:
                construction.setdefault(key, {"designation": scope, "name": scope})
            if parent:
                excluded["assembly_detail"] += 1
            elif row["steel_class"] and row["diameter_mm"]:
                steel = (canon_class(row["steel_class"]), row["diameter_mm"])
                add("rebar", key, f"Арматура {steel[0]} Ø{steel[1]}", row["mass_total_kg"], "кг", row, steel=steel)
            elif row["group"] == "Сборочные единицы":
                add("rebar", key, f"Арматурная деталь {pos}", row["mass_total_kg"], "кг", row)
            else:
                excluded["missing_material"] += 1
        elif kind == "spec_assembly":
            excluded["assembly_detail"] += 1
        elif kind == "spec_coupler" and row["diameter_mm"]:
            add("count", "", f"Муфта {pos} Ø{row['diameter_mm']}", row["qty"], "шт", row)
        elif kind in ("spec_embedded", "spec_anchor"):
            if parent:
                label = "Закладная" if kind == "spec_embedded" else "Анкерный блок"
                add("count", "", f"{label} {parent} · {pos}: {row['name']}", row["qty"], "шт", row)
            else:
                excluded["missing_amount"] += 1
    return construction, list(rows.values()), dict(excluded)


def prepare(db, album, record, source, options):
    def fail(message):
        raise HTTPException(409, message)

    cipher = record["cipher_norm"]
    if len(cipher) > 64:
        fail("Шифр превышает размер поля альбома")
    publication = db.get(AlbumRdPublication, album.id)
    owner = db.scalar(select(AlbumRdPublication).where(AlbumRdPublication.cipher_norm == cipher))
    if owner and owner.album_id != album.id:
        fail("Комплект уже связан с другим альбомом")
    if {a.id for a in candidates(db, album.site_id, cipher)} != {album.id}:
        fail("Шифр РД должен однозначно совпадать с текущим или прежним шифром открытого альбома")
    if publication and publication.cipher_norm != cipher:
        fail("С этим альбомом уже связан другой комплект РД")
    source_section = NUMBERED_SECTION.fullmatch(normalize(record["stamp_section"]))
    target_section = NUMBERED_SECTION.fullmatch(normalize(album.section.name)) if album.section else None
    if source_section and target_section and int(source_section[1]) != int(target_section[1]):
        fail("Номер секции в штампе РД отличается от секции альбома")
    same_mapping = publication and all(publication.options.get(k) == getattr(options, k)
                                       for k in ("concrete_work_id", "rebar_work_id"))
    if (same_mapping and publication.file_sha256 == record["file_sha256"]
            and (not options.replace_existing or publication.options.get("replace_existing"))):
        return {"already_applied": True, "rows": [], "excluded": {}, "issues": [],
                "can_apply": False, "counts": {}, "token": None}
    old = integer_or_none(publication.revision) if publication else None
    new = integer_or_none(record["revision"])
    if old is not None and new is not None and new < old:
        fail("Более новая ревизия уже сохранена в альбоме")

    construction, proposals, excluded = source_rows(source)
    nodes = defaultdict(list)
    for node in db.scalars(select(AlbumConstruction).where(AlbumConstruction.album_id == album.id)):
        nodes[scope_key(node.designation)].append(node)
    material_names = defaultdict(list)
    for material in db.scalars(select(Material)):
        material_names[material_identity(material.name)].append(material)
    steel_types = defaultdict(list)
    for mt in db.scalars(select(MaterialType).where(MaterialType.is_rebar.is_(True))):
        steel_types[canon_class(mt.grade or ""), mt.diameter].append(mt)
    units = list(db.scalars(select(Unit).order_by(Unit.id)))
    inactive_units = {unit.name for unit in units if not unit.is_active}
    existing = {kind: {(item.construction_id, getattr(item, REF_ID[kind])): item
                        for item in db.scalars(select(model).where(model.album_id == album.id))}
                for kind, model in PLAN_MODEL.items()}
    managed = {(m["kind"], m["id"]): m["hash"] for m in publication.managed} if publication else {}
    book = list(workbook_entries(db, ("concrete_plan", "rebar_plan"), album_id=album.id))
    original_rebar = list(db.scalars(select(RebarPosition).where(
        RebarPosition.album_id == album.id, RebarPosition.is_active.is_(True),
        RebarPosition.planned_weight > 0,
    )))
    original_concrete = list(db.scalars(select(ConcreteStructure).where(
        ConcreteStructure.album_id == album.id, ConcreteStructure.is_active.is_(True), ConcreteStructure.volume > 0,
    )))
    specialty_plans = {kind: [(p, ref) for a, p, ref, _ in plan_rows(db, kind) if a.id == album.id]
                       for kind in ("concrete", "rebar")}
    rows, issues, touched = [], [], set()

    for key, info in construction.items():
        matches = nodes[key]
        if len(matches) > 1 or (matches and matches[0].is_group):
            issues.append(f"Обозначение {info['designation']} занято группой или несколькими конструкциями.")
            continue
        if len(info["designation"]) > 64 or len(info["name"]) > 255:
            issues.append("Наименование или обозначение конструкции слишком длинное.")
            continue
        current = matches[0] if matches else None
        rows.append({"kind": "constructions", "action": "skip" if current else "create",
                     "name": info["name"], "scope": info["designation"], "scope_key": key,
                     "scope_id": current.id if current else None, "before": current.name if current else None})

    def plan(kind, proposal, ref, unit, factor, reason=None, steel_type_id=None):
        key = proposal["scope"]
        node = nodes[key][0] if len(nodes[key]) == 1 else None
        current = existing[kind].get((node.id if node else None, ref.id)) if ref and (node or not key) else None
        old_state = before(current, kind)
        amount = proposal["amount"] / factor
        note = " · ".join(sorted(proposal["notes"])) or None
        if current:
            touched.add((kind, current.id))
        if not reason and current and current.unit_id != unit.id:
            message = f"Единица существующей позиции «{proposal['name']}» отличается от справочника."
            issues.append(message)
            return "skip", message
        if reason:
            action = "skip"
        elif current is None:
            action = "create"
        elif abs(Decimal(old_state["quantity"]) - amount) < Decimal("0.0000001") and old_state["active"]:
            reason, action = "Такой план уже сохранён", "skip"
        elif (managed.get((kind, current.id)) == digest(old_state) or options.replace_existing):
            action = "update"
        else:
            reason, action = "Существующий план сохранён. Для замены включите обновление существующих позиций.", "skip"
        rows.append({
            "kind": kind, "action": action, "name": ref.name if ref else proposal["name"],
            "scope": construction[key]["designation"] if key else None, "scope_key": key,
            "scope_id": node.id if node else None, "before": old_state, "quantity": str(amount),
            "unit": unit.name if unit else proposal["unit"], "unit_id": unit.id if unit else None,
            "ref_id": ref.id if ref else None, "note": note, "reason": reason, "steel": proposal["steel"],
            "source_ids": proposal["source_ids"], "steel_type_id": steel_type_id,
        })
        return action, reason

    def book_overlap(proposal, ref):
        key, family = proposal["scope"], proposal["family"]
        for _, row in book:
            if row.stream != family + "_plan" or row.details.get("plan") is None:
                continue
            book_key = scope_key(row.details.get("position" if family == "concrete" else "element"))
            if family == "rebar" and (not key or not book_key):
                return True  # An unallocated takeoff can contain any detailed row.
            if book_key != key:
                continue
            if ref and row.catalog and row.catalog.material_id == ref.id:
                return True
            if family == "concrete" and material_identity(f"Бетон {row.details.get('grade')}") == material_identity(proposal["name"]):
                return True
            if family == "rebar" and proposal["steel"] == (
                canon_class(row.details.get("grade") or ""), row.details.get("diameter"),
            ):
                return True
        return False

    def overlap_reason(proposal, ref):
        family, key, steel = proposal["family"], proposal["scope"], proposal["steel"]
        if book_overlap(proposal, ref):
            return "Эта потребность уже учтена в подтверждённой книге Excel"
        # Avoid adding an unallocated plan or a detailed one to an existing total
        # when there is no key proving they describe different scopes.
        for item, other in specialty_plans.get(family, []):
            other_key = scope_key(item.construction.designation) if item.construction else ""
            if other_key == key:
                continue
            if other_key and key:
                continue
            if (family == "rebar" and (isinstance(item, AlbumWorkItem)
                    or not item.material.material_type_id or not steel)
                    or isinstance(item, AlbumMaterialItem)
                    and material_identity(other.name) == material_identity(proposal["name"])):
                if (item.__class__ == AlbumMaterialItem and (MATERIALS, item.id) in managed
                        and managed[MATERIALS, item.id] == digest(before(item, MATERIALS))):
                    continue
                if (item.__class__ == AlbumWorkItem and (WORKS, item.id) in managed
                        and managed[WORKS, item.id] == digest(before(item, WORKS))):
                    continue
                return "В альбоме есть план без точного распределения; возможен повтор объёма"
        if family == "rebar":
            for p in original_rebar:
                p_scope = scope_key(p.element or p.construct)
                p_steel = (canon_class(p.grade or ""), p.diameter)
                if (not key or not p_scope or p_scope == key) and (not steel or p_steel == steel):
                    return "Арматура уже учтена в действующем своде этого альбома"
        if family == "concrete":
            if any(scope_key(p.element) == key or scope_key(p.name) == key for p in original_concrete):
                return "Объём конструкции уже учтён в действующем своде бетона"
            if any(not p.element and not p.name for p in original_concrete):
                return "В своде бетона есть объём без обозначения; возможен повтор"
        return None

    work_totals = {}
    for proposal in proposals:
        family, steel = proposal["family"], proposal["steel"]
        matches = material_names[material_identity(proposal["name"])]
        mt = steel_types[steel][0] if steel and len(steel_types[steel]) == 1 else None
        if mt:
            matches = list({m.id: m for m in [*matches, *(m for refs in material_names.values()
                            for m in refs if m.material_type_id == mt.id)]}.values())
            if any(m.material_type_id not in (None, mt.id) for m in matches):
                issues.append(f"Несовместимый тип материала «{proposal['name']}».")
                continue
        if (steel and len(steel_types[steel]) > 1) or len(matches) > 1:
            issues.append(f"Несколько записей справочника для «{proposal['name']}».")
            continue
        ref = matches[0] if matches else None
        unit = ref.unit if ref else next((u for u in units if u.is_active and units_match(u, family) == 1), None)
        if not unit and proposal["unit"] in inactive_units:
            issues.append(f"Единица «{proposal['unit']}» уже есть в справочнике и неактивна.")
            continue
        factor = units_match(unit, family) if unit else 1
        if ref and (not ref.is_active or not unit or not unit.is_active or not factor):
            issues.append(f"Материал «{ref.name}» неактивен или имеет другую единицу.")
            continue
        if len(proposal["name"]) > 255:
            issues.append(f"Наименование материала «{proposal['name'][:80]}…» слишком длинное.")
            continue
        why = overlap_reason(proposal, ref)
        action, reason = plan(MATERIALS, proposal, ref, unit, factor, why, mt.id if mt else None)
        work_id = getattr(options, f"{family}_work_id", None)
        if work_id and not why:
            # Use the accepted RD quantity for explicit work mappings. Do not
            # backfill works from a material whose conflicting plan was kept.
            if action == "skip" and reason != "Такой план уже сохранён":
                continue
            key = (work_id, proposal["scope"], family)
            target = work_totals.setdefault(key, {**proposal, "amount": Decimal(0), "notes": set(),
                                                  "source_ids": [], "steel": None})
            target["amount"] += proposal["amount"]
            target["source_ids"].extend(proposal["source_ids"])
    for family in ("concrete", "rebar"):
        work_id = getattr(options, f"{family}_work_id")
        if work_id:
            ref = db.get(WorkType, work_id)
            if (not ref or not ref.is_active or ref.is_shop or not getattr(ref, f"is_{family}")
                    or not ref.unit or not ref.unit.is_active or not units_match(ref.unit, family)):
                issues.append("Выберите действующий вид работ соответствующей специализации и единицы.")
                continue
            for (wid, _, name), proposal in work_totals.items():
                if wid == work_id and name == family:
                    plan(WORKS, {**proposal, "name": ref.name}, ref, ref.unit, units_match(ref.unit, family))

    for (kind, item_id), old_hash in managed.items():
        if (kind, item_id) in touched:
            continue
        item = db.get(PLAN_MODEL[kind], item_id)
        if not item or item.album_id != album.id:
            continue
        state = before(item, kind)
        same = old_hash == digest(state)
        ref = db.get(Material if kind == MATERIALS else WorkType, state["ref_id"])
        rows.append({
            "kind": kind, "action": "remove" if same else "skip",
            "name": ref.name, "scope": item.construction.designation if item.construction else None,
            "before": state, "quantity": None, "unit": item.unit.name if item.unit else None,
            "reason": "Позиция отсутствует в новом плане РД" if same else "Изменено вручную, позиция сохранена",
        })

    counts = dict(Counter(r["action"] for r in rows))
    return {
        "already_applied": False, "rows": rows, "excluded": excluded, "issues": issues,
        "counts": counts, "can_apply": bool(rows) and not issues,
        "token": digest([album.id, album.site_id, album.section_id, album.code, album.former_codes,
                         record["file_sha256"], options.model_dump(),
                         rows, issues, publication.file_sha256 if publication else None]),
    }


def apply(db, album, record, options, preview):
    publication = db.get(AlbumRdPublication, album.id)
    managed = {(p["kind"], p["id"]): p["hash"] for p in publication.managed} if publication else {}
    scopes, refs, units = {}, {}, {}
    for row in preview["rows"]:
        if row["kind"] != "constructions":
            continue
        node_id = row["scope_id"]
        if node_id is None:
            node = AlbumConstruction(album_id=album.id, designation=row["scope"], name=row["name"],
                                     designation_key=normalize(row["scope"]), is_group=False)
            db.add(node)
            db.flush()
            node_id = node.id
        scopes[row["scope_key"]] = node_id
    for row in preview["rows"]:
        kind, action = row["kind"], row["action"]
        if kind == "constructions" or action == "skip":
            continue
        state = row["before"]
        model = PLAN_MODEL[kind]
        if action == "remove":
            item = db.get(model, state["id"])
            db.delete(item)
            managed.pop((kind, item.id), None)
            continue
        ref_id = row["ref_id"]
        unit_id = row["unit_id"]
        if unit_id is None:
            label = row["unit"]
            if label not in units:
                unit = Unit(name=label)
                db.add(unit)
                db.flush()
                units[label] = unit.id
            unit_id = units[label]
        if kind == MATERIALS:
            if ref_id is None:
                name = material_identity(row["name"])
                if name not in refs:
                    refs[name] = new_reference(db, MATERIALS, row["name"], unit_id)
                ref_id = refs[name].id
            if row["steel"]:
                type_id = row["steel_type_id"]
                if type_id is None:
                    type_id = ensure_rebar_material(db, row["steel"][1], row["steel"][0]).id
                db.get(Material, ref_id).material_type_id = type_id
        else:
            work = db.get(WorkType, ref_id)
            if work.catalog_only:
                from .site_catalog import link_to_site
                link_to_site(db, WORKS, album.site_id, work.id)
        item = db.get(model, state["id"]) if state else model(
            album_id=album.id, unit_id=unit_id, construction_id=scopes.get(row["scope_key"]),
            **{REF_ID[kind]: ref_id},
        )
        if not state:
            db.add(item)
        setattr(item, QUANTITY[kind], float(row["quantity"]))
        owned = bool(state and managed.get((kind, item.id)) == digest(state))
        if not state or owned:
            item.note = row["note"]
        if kind == WORKS:
            item.is_active = True
        db.flush()
        # Own only new rows and rows already managed by the PDF importer.
        if not state or owned:
            managed[kind, item.id] = digest(before(item, kind))
        else:
            managed.pop((kind, item.id), None)
    if not publication:
        publication = AlbumRdPublication(album_id=album.id, cipher_norm=record["cipher_norm"])
        db.add(publication)
    publication.file_sha256 = record["file_sha256"]
    publication.revision = record["revision"]
    publication.options = options.model_dump()
    publication.managed = [{"kind": k, "id": i, "hash": h} for (k, i), h in managed.items()]
    db.flush()
