"""Group plans and execution on the album card by shared reference, construction and unit."""
from collections import defaultdict
from sqlalchemy import select
from ..models import AlbumRdPublication, AlbumConstruction, Material, WorkFact, WorkType
from .album_constructions import brief
from .excel_history import workbook_entries
from .material_accounting import material_usage


def complete_album(db, album_id, works, materials):
    nodes = {n.id: brief(n) for n in db.scalars(select(AlbumConstruction).where(AlbumConstruction.album_id == album_id))}
    refs = {m.id: m for m in db.scalars(select(Material))}
    work_types = {w.id: w for w in db.scalars(select(WorkType))}
    plans = {"works": defaultdict(float), "materials": defaultdict(float)}
    actual = {"works": defaultdict(float), "materials": defaultdict(float)}
    streams = ("rebar_install", "concrete_fact", "rebar_shop")
    if db.get(AlbumRdPublication, album_id) is None:
        streams += ("rebar_plan", "concrete_plan")
    for _, r in workbook_entries(db, streams, album_id=album_id):
        if not r.catalog:
            continue
        unit = "м3" if r.stream.startswith("concrete") else "кг"
        for kind, ref in (("works", r.catalog.work_type_id), ("materials", r.catalog.material_id)):
            if not ref:
                continue
            key = ref, r.catalog.construction_id, unit
            if r.stream.endswith("_plan") and r.details["plan"] is not None:
                plans[kind][key] += r.amount
            elif kind == "works" and r.record_date:
                actual[kind][key] += r.amount
    for f in db.scalars(select(WorkFact).where(WorkFact.album_id == album_id)):
        if f.work_type:
            actual["works"][f.work_type_id, f.construction_id, f.work_type.unit.name if f.work_type.unit else None] += f.volume
    for m in material_usage(db, album_id=album_id):
        actual["materials"][m["material_id"] or m["name"] or m["kind"], m["construction_id"], m["unit"]] += m["quantity"]
    for kind, rows, ref_col, plan_col, done_col in (
        ("works", works, "work_type_id", "planned_volume", "fact_volume"),
        ("materials", materials, "material_id", "planned_quantity", "used_quantity"),
    ):
        existing = {(r[ref_col], r["construction_id"], r["unit"]): r for r in rows}
        for key in dict.fromkeys([*plans[kind], *actual[kind]]):
            ref, cid, unit = key
            row = existing.get(key)
            if row is None:
                obj = (work_types if kind == "works" else refs).get(ref)
                name = obj.name if obj else str(ref)
                row = {ref_col: ref if obj else None, "id": f"{kind}:{ref}:{cid}:{unit}", "read_only": True,
                       "code": obj.code if obj else None, "work_type_code": obj.code if obj else None,
                       "album_id": album_id, "construction_id": cid, "construction": nodes.get(cid),
                       "unit": unit, "work_type" if kind == "works" else "name": name,
                       plan_col: None, "is_active": True}
                rows.append(row)
            if key in plans[kind]:
                row[plan_col] = round(plans[kind][key], 3)
                row["note"] = "Проект по подтверждённой книге"
                row["read_only"] = True
            row[done_col] = round(actual[kind][key], 3)
            if kind == "works":
                row["percent"] = round(100 * row[done_col] / row[plan_col], 1) if row[plan_col] else None
