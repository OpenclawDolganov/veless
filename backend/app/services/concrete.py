"""Прогресс бетонирования: «уложено» в своде по бетону.

Свод заказчика (вкладка «Свод», 141 конструкция / 267 работ) задаёт ПЛАН по
конструкциям, а факт укладки приходит из ежедневных отчётов прорабов —
в факте есть альбом РД и секция, но нет привязки к конкретной конструкции.

Правило расчёта (честное и воспроизводимое):
  1. факты с видом работ, у которого признак «Бетонные работы» (is_concrete),
     группируются по связке «альбом РД + секция»;
  2. внутри группы фактический объём распределяется по конструкциям свода
     пропорционально их плановому объёму;
  3. факт без альбома распределяется только внутри указанной секции или зоны;
  4. факты без места и факты, для которых нет подходящих конструкций,
     остаются нераспределёнными.

Пересчёт вызывается после создания/правки/удаления бетонного факта, после
перезагрузки свода из файла и вручную: `POST /api/concrete/recalc`.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ConcreteStructure, DrawingAlbum, WorkFact, WorkType
from .work_location import section_for, zone_branch


def concrete_fact_buckets(db: Session, include_scope=False, include_type=False):
    """Фактический объём бетона по связкам «альбом + секция»."""
    scope = WorkFact.construction_id if include_scope else func.nullif(1, 1)
    work_type = WorkFact.work_type_id if include_type else func.nullif(1, 1)
    rows = db.execute(
        select(WorkFact.album_id, WorkFact.section_id, WorkFact.zone_id, scope, work_type, func.coalesce(func.sum(WorkFact.volume), 0.0))
        .join(WorkType, WorkType.id == WorkFact.work_type_id)
        .where(WorkType.is_concrete.is_(True))
        .group_by(WorkFact.album_id, WorkFact.section_id, WorkFact.zone_id, scope, work_type)
    ).all()
    return [(a, s, z, c, *((w,) if include_type else ()), float(v or 0))
            for a, s, z, c, w, v in rows if float(v or 0) > 0]


def allocation_groups(db, structures, *, include_scope=False, include_type=False):
    locations = [(c, section_for(c)) for c in structures]
    zones = {}
    for bucket in concrete_fact_buckets(db, include_scope, include_type):
        album_id, section_id, zone_id, construction_id = bucket[:4]
        work_type_id = bucket[4] if include_type else None
        volume = bucket[-1]
        scope = (album_id, construction_id) if include_scope else ()
        scope += (work_type_id,) if include_type else ()
        if not any((album_id, section_id, zone_id)):
            yield ([], volume, *scope)
            continue
        album = db.get(DrawingAlbum, album_id) if album_id else None
        if album_id and (not album or (section_id and section_id != album.section_id)):
            yield ([], volume, *scope)
            continue
        if zone_id and zone_id not in zones:
            zones[zone_id] = set(zone_branch(db, zone_id))
        yield [c for c, section in locations
               if (album_id is None or c.album_id == album_id)
               and (section_id is None or (section and section.id == section_id))
               and (zone_id is None or (section and section.zone_id in zones[zone_id]))], volume, *scope


def unallocated_volume(db, structures):
    return round(sum(v for group, v in allocation_groups(db, structures) if not group), 2)


def recalc_poured(db: Session, *, commit: bool = True) -> dict:
    """Пересчитывает «уложено» по всем конструкциям свода."""
    db.flush()
    structures = list(db.scalars(
        select(ConcreteStructure).where(ConcreteStructure.is_active.is_(True))).all())
    for c in structures:
        c.poured_volume = 0.0

    unallocated = 0.0
    for group, volume in allocation_groups(db, structures):
        if not group:
            unallocated += volume
            continue
        plan_total = sum(float(c.volume or 0) for c in group)
        if plan_total <= 0:
            share = volume / len(group)
            for c in group:
                c.poured_volume = round(float(c.poured_volume or 0) + share, 3)
        else:
            for c in group:
                c.poured_volume = round(float(c.poured_volume or 0)
                                        + volume * float(c.volume or 0) / plan_total, 3)

    poured = round(sum(float(c.poured_volume or 0) for c in structures), 2)
    plan = round(sum(float(c.volume or 0) for c in structures), 2)
    if commit:
        db.commit()
    else:
        db.flush()
    return {"structures": len(structures), "poured": poured, "volume": plan, "unallocated": round(unallocated, 2),
            "percent": round(poured / plan * 100, 1) if plan else 0.0}


def workbook_concrete(db, published):
    """Project confirmed workbook rows into the register without copying them into work facts."""
    from ..models import ExcelHistoryRow
    from .excel_history import history_entries

    streams = ("concrete_plan", "concrete_fact")
    ids = select(ExcelHistoryRow.album_id).where(ExcelHistoryRow.stream.in_(streams))
    by_site = defaultdict(list)
    for album in db.scalars(select(DrawingAlbum).where(DrawingAlbum.id.in_(ids))):
        by_site[album.site_id].append(album)
    rows, planned_albums = {}, set()
    for site_id, albums in by_site.items():
        for album, entry, position, overlap, at_album in history_entries(db, site_id, albums, streams):
            is_plan = entry.stream == "concrete_plan"
            if is_plan:
                if album.id in published:
                    continue
                planned_albums.add(album.id)
            plan = entry if is_plan else position
            details = (plan or entry).details
            key = (f"excel:{plan.batch_id}:{plan.row_no}" if plan else
                   f"excel-fact:{entry.batch_id}:{entry.row_no}")
            if key not in rows:
                element = " · ".join(filter(None, (details["position"], details["axis"], details["level"])))
                row = ConcreteStructure(id=key, album=album, album_id=album.id, album_code=album.code,
                                        name=details["construct"], element=element, mark=details["grade"],
                                        volume=details["plan"] if plan and album.id not in published else None, poured_volume=0.0,
                                        works_count=1, source="Excel", is_active=True)
                row.scope_id = (plan or entry).catalog.construction_id if (plan or entry).catalog else None
                row.work_type_id = entry.catalog.work_type_id if entry.catalog else None
                rows[key] = row
            row = rows[key]
            if not is_plan:
                if overlap:
                    if entry.amount:
                        row.history_overlap = True
                        if not at_album:
                            row.unallocated_overlap = True
                else:
                    row.poured_volume += entry.amount
    return list(rows.values()), planned_albums


def balance_poured(row):
    """Unplanned Excel execution is visible but does not consume another project's plan."""
    return (0.0 if (row.source == "Excel" and row.volume is None) or getattr(row, "unlinked_plan", False)
            else row.poured_volume or 0.0)


def row_remaining(row):
    if row.volume is None or getattr(row, "history_overlap", False):
        return None
    return round(row.volume - balance_poured(row), 3)


def concrete_view(db):
    """Return the full register and unallocated facts for read-only views."""
    from ..models import AlbumConstructionMember, AlbumWorkItem
    from .album_pdf_plan import rows_by_album
    from .album_specialty_plan import plan_rows, unit_factor
    from .catalog_identity import material_identity
    from .site_catalog import normalize

    published = rows_by_album(db)
    excel_rows, planned_albums = workbook_concrete(db, published)
    rows = list(db.scalars(select(ConcreteStructure).where(ConcreteStructure.is_active.is_(True))))
    rows = [row for row in rows if row.album_id not in planned_albums and row.album_id not in published]
    imported_albums = {row.album_id for row in rows}
    # Legacy unscoped BOQ lines and the Excel takeoff can represent the same album plan.
    excel_scopes = {(r.album_id, r.scope_id) for r in excel_rows if r.volume is not None}
    excel_marks = {(r.album_id, r.scope_id, material_identity(f"Бетон {r.mark or ''}"))
                   for r in excel_rows if r.volume is not None}
    plans = [(album, plan, ref, qty) for album, plan, ref, qty in plan_rows(db, "concrete")
             if (album.id not in planned_albums or (plan.construction_id and (
                 (album.id, plan.construction_id) not in excel_scopes or (
                     not isinstance(plan, AlbumWorkItem)
                     and (album.id, plan.construction_id, material_identity(ref.name)) not in excel_marks))))
             and (not isinstance(plan, AlbumWorkItem)
                 or plan.construction_id is not None or album.id not in imported_albums)]
    if not plans and not excel_rows:
        return rows, unallocated_volume(db, rows)

    # An exact designation in the original register identifies the same construction.
    by_scope = defaultdict(list)
    for album, plan, ref, quantity in plans:
        by_scope[album.id, plan.construction_id].append((album, plan, ref, quantity))
    designations = {(aid, normalize(items[0][1].construction.designation))
                    for (aid, cid), items in by_scope.items() if cid is not None}
    rows = [c for c in rows if not any(
        (c.album_id, normalize(value)) in designations for value in (c.element, c.name))]
    for (aid, cid), entries in by_scope.items():
        album, plan, ref, _ = entries[0]
        node = plan.construction
        is_work = isinstance(plan, AlbumWorkItem)
        rows.append(ConcreteStructure(
            id=f"rd:{aid}:{cid}", album=album, album_id=aid, album_code=album.code,
            name=node.name if node else album.name, element=node.designation if node else None,
            mark=None if is_work else ", ".join(item[2].name for item in entries),
            volume=sum(item[3] for item in entries), works_count=len(entries) if is_work else 1,
            work_type_id=ref.id if is_work else None, source="РД", is_active=True,
        ))
    exact = {(aid, cid): f"rd:{aid}:{cid}" for aid, cid in by_scope if cid is not None}
    groups = defaultdict(list)
    for group_id, member_id in db.execute(select(AlbumConstructionMember.group_id, AlbumConstructionMember.member_id)):
        groups[member_id].append(group_id)
    row_by_id = {row.id: row for row in rows}
    poured = defaultdict(float)
    unmatched_excel = []
    unallocated_overlaps = set()
    for row in excel_rows:
        scope = (row.album_id, row.scope_id)
        entries = by_scope.get(scope, ())
        material_match = (row.scope_id is not None and row.mark and any(
            not isinstance(item, AlbumWorkItem) and material_identity(ref.name) ==
            material_identity(f"Бетон {row.mark}") for _, item, ref, _ in entries))
        work_match = (len(entries) == 1 and isinstance(entries[0][1], AlbumWorkItem)
                      and row.work_type_id == entries[0][1].work_type_id
                      and unit_factor(entries[0][2].unit, "concrete") == 1)
        if row.album_id in published and (material_match or work_match):
            target = f"rd:{row.album_id}:{row.scope_id}"
            poured[target] += row.poured_volume
            if getattr(row, "unallocated_overlap", False):
                unallocated_overlaps.add(target)
        else:
            unmatched_excel.append(row)
    excel_rows = unmatched_excel
    native_for_pdf = defaultdict(float)
    native_for_import = defaultdict(float)
    unallocated = 0.0
    for candidates, volume, aid, cid, work_type_id in allocation_groups(db, rows + excel_rows, include_scope=True, include_type=True):
        if aid in published and cid is None:
            entries = by_scope.get((aid, None), ())
            target = f"rd:{aid}:None"
            if (len(entries) == 1 and isinstance(entries[0][1], AlbumWorkItem)
                    and entries[0][1].work_type_id == work_type_id
                    and unit_factor(entries[0][2].unit, "concrete") == 1
                    and any(c.id == target for c in candidates)):
                poured[target] += volume
            else:
                native_for_pdf[aid] += volume
            continue
        if aid in planned_albums:
            matched = [c for c in candidates if cid is not None and getattr(c, "scope_id", None) == cid]
            if matched and (aid, cid) in exact:
                # A construction with different marks in two sources needs a material-level fact.
                unallocated += volume
                continue
            if len(matched) == 1:
                matched[0].poured_volume += volume
                continue
            if (aid, cid) not in exact:
                native_for_import[aid] += volume
                continue
        if aid is None and any(c.album_id in planned_albums or c.album_id in published for c in candidates):
            # A section/zone total cannot be reliably split between workbook and legacy albums.
            unallocated += volume
            continue
        candidates = [c for c in candidates if c.source != "Excel"]
        if cid is not None:
            direct = exact.get((aid, cid))
            matches = [exact[aid, gid] for gid in groups[cid] if (aid, gid) in exact]
            if direct or matches:
                allowed = {direct} if direct else set(matches)
                candidates = [c for c in candidates if c.id in allowed] if len(allowed) == 1 else []
            else:
                candidates = [c for c in candidates if isinstance(c.id, int) or c.id == f"rd:{aid}:None"]
        if not candidates:
            if aid in published:
                native_for_pdf[aid] += volume
            else:
                unallocated += volume
            continue
        total = sum(c.volume or 0 for c in candidates)
        for row in candidates:
            poured[row.id] += volume * (row.volume / total if total else 1 / len(candidates))
    # Rebuild detached display rows, leaving the persisted Excel recalc untouched.
    for key, row in row_by_id.items():
        attrs = {c.key: getattr(row, c.key) for c in ConcreteStructure.__table__.columns}
        attrs.update(album=row.album, section=row.section, poured_volume=round(poured[key], 3))
        display = ConcreteStructure(**attrs)
        if key in unallocated_overlaps:
            display.history_overlap = display.unallocated_overlap = True
        row_by_id[key] = display
    web_rows = []
    for aid, volume in (native_for_import | native_for_pdf).items():
        album = db.get(DrawingAlbum, aid)
        row = ConcreteStructure(id=f"web:{aid}", album=album, album_id=aid, album_code=album.code,
                                         name=("Веб-факт без привязки к позициям РД" if aid in published else
                                               "Веб-факт без распределения по строкам Excel"),
                                         volume=None, poured_volume=volume, works_count=0,
                                         source="Веб-учёт", is_active=True)
        row.unlinked_plan = aid in published
        web_rows.append(row)
    return list(row_by_id.values()) + excel_rows + web_rows, round(unallocated, 2)
