"""Material usage by album, construction and unit, read from operational and historical sources."""
from collections import Counter

from sqlalchemy import case, func, select
from ..models import (FactMaterial, Material, RebarPosition, ShiftMaterialItem, ShiftReport, ShiftWorkItem,
                      WorkbookCatalogLink, ExcelHistoryRow, WorkFact)
from .excel_history import workbook_entries
from .rebar import rebar_install_details


def material_usage(db, start=None, end=None, album_id=None):
    facts = select(FactMaterial, WorkFact).join(WorkFact, WorkFact.id == FactMaterial.fact_id)
    shifts = (select(ShiftMaterialItem, ShiftReport, ShiftWorkItem).join(ShiftReport,
              ShiftReport.id == ShiftMaterialItem.report_id).outerjoin(ShiftWorkItem,
              ShiftWorkItem.id == ShiftMaterialItem.work_item_id))
    album = case((ShiftWorkItem.id.is_not(None), ShiftWorkItem.album_id), else_=ShiftReport.album_id)
    details = rebar_install_details().c
    bars = select(details.weight, RebarPosition, WorkFact).select_from(details.weight.table).join(
        WorkFact, WorkFact.id == details.fact_id).outerjoin(RebarPosition, RebarPosition.id == details.position_id)
    if start:
        facts, bars = (q.where(WorkFact.fact_date >= start) for q in (facts, bars))
        shifts = shifts.where(ShiftReport.report_date >= start)
    if end:
        facts, bars = (q.where(WorkFact.fact_date <= end) for q in (facts, bars))
        shifts = shifts.where(ShiftReport.report_date <= end)
    if album_id:
        facts = facts.where(WorkFact.album_id == album_id)
        bars = bars.where(func.coalesce(RebarPosition.album_id, WorkFact.album_id) == album_id)
        shifts = shifts.where(album == album_id)

    def entry(day, who, wt, aid, cid, mid, name, unit, quantity, source, kind=""):
        return dict(day=day, foreman=who.full_name if who else "", work=wt.name if wt else "",
                    album_id=aid, construction_id=cid, material_id=mid, name=name, unit=unit,
                    quantity=quantity, source=source, kind=kind)

    def unit_name(m):
        unit = m.unit or (m.material.unit if m.material else None)
        return unit.name if unit else ""

    def signature(fid, m):
        return fid, m.material_id, m.material_type_id, unit_name(m), m.quantity, m.note

    represented = Counter()
    for m, rep, item in db.execute(shifts):
        loc = item or rep
        if item and item.fact_id:
            represented[signature(item.fact_id, m)] += 1
        yield entry(rep.report_date, rep.foreman, item.work_type if item else None, loc.album_id,
                    m.construction_id or (item.construction_id if item else None), m.material_id,
                    m.material.name if m.material else m.manual_name or "", unit_name(m),
                    m.quantity, "сменный отчёт", m.material_type.name if m.material_type else "")
    for m, fact in db.execute(facts):
        if represented[signature(fact.id, m)]:
            represented[signature(fact.id, m)] -= 1
            continue
        yield entry(fact.fact_date, fact.foreman, fact.work_type, fact.album_id, fact.construction_id,
                    m.material_id, m.material.name if m.material else "", unit_name(m),
                    m.quantity, "факт", m.material_type.name if m.material_type else "")
    materials = {m.id: m for m in db.scalars(select(Material))}
    by_type = {}
    for m in materials.values():
        if m.material_type_id and m.unit and m.unit.name == "кг":
            by_type.setdefault(m.material_type_id, []).append(m)
    plan_scopes = {}
    links = select(WorkbookCatalogLink.position_id, WorkbookCatalogLink.construction_id,
                   WorkbookCatalogLink.material_id).join(ExcelHistoryRow).where(
                   ExcelHistoryRow.is_excluded.is_not(True), ExcelHistoryRow.stream == "rebar_plan", WorkbookCatalogLink.position_id.is_not(None))
    if album_id:
        links = links.where(ExcelHistoryRow.album_id == album_id)
    for pid, cid, mid in db.execute(links):
        plan_scopes.setdefault(pid, set()).add((cid, mid))
    for weight, pos, fact in db.execute(bars):
        types = by_type.get(pos.material_type_id, []) if pos else []
        m = types[0] if len(types) == 1 else None
        label = pos.material_type.name if pos and pos.material_type else "Арматура"
        aid = pos.album_id if pos and pos.album_id else fact.album_id
        cid = fact.construction_id if aid == fact.album_id else None
        scopes = plan_scopes.get(pos.id, set()) if pos else set()
        if len(scopes) == 1:
            plan_cid, mid = next(iter(scopes))
            cid, m = plan_cid or cid, materials.get(mid) or m
        yield entry(fact.fact_date, fact.foreman, fact.work_type, aid, cid,
                    m.id if m else None, m.name if m else label, "кг", weight, "арматурная позиция", label)
    for a, r in workbook_entries(db, ("concrete_fact", "rebar_install"), album_id=album_id, start=start, end=end):
        link = r.catalog
        m = materials.get(link.material_id) if link else None
        steel = r.stream == "rebar_install"
        yield dict(day=r.record_date, album_id=a.id, construction_id=link.construction_id if link else None,
                   material_id=m.id if m else None, name=m.name if m else r.details["grade"],
                   work="Монтаж арматуры" if steel else r.details["work"], foreman=r.details.get("foreman"),
                   unit="кг" if steel else "м3", quantity=r.amount, source="Excel", kind=r.details["grade"])
