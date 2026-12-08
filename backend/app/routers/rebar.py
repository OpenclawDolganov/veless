"""Арматура: свод отчёта по армированию (страница /rebar, вкладка «Свод»).

2018 позиций, 18 альбомов РД (привязка к альбомам базы мест выполнения работ по
текущему/прежнему шифру), материалы «Арматура А500/А240 Ø8–28» (кг).
KPI: проект / изготовлено / смонтировано / остаток / готовность.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import write_audit
from ..database import get_db
from ..deps import get_or_404, position_brief
from ..load_rebar import load_rebar
from ..models import (
    DrawingAlbum,
    MaterialType,
    RebarPosition,
    Section,
    ShopRecord,
    WorkFact,
)
from ..security import ADMIN, current_user, require_roles
from ..services import exports
from ..services.rebar import (normalize_album_code, rebar_install_details, rebar_install_rows,
                             rebar_kpi, rebar_view, recalc_position_totals)
from ..services.xlsx import filename

from ..services.work_location import place_path, section_for, zone_branch

router = APIRouter(prefix="/rebar", tags=["rebar"])
DbDep = Annotated[Session, Depends(get_db)]


def _filtered(db: Session, album_id: int | None, album_code: str | None, section_id: int | None,
              diameter: float | None, grade: str | None, search: str | None,
              only_moving: bool, zone_id: int | None = None) -> list[RebarPosition]:
    zones = set(zone_branch(db, zone_id)) if zone_id else None
    items = [p for p in rebar_view(db)
             if (not album_id or p.album_id == album_id)
             and (not album_code or p.album_code == normalize_album_code(album_code))
             and (not section_id or (section_for(p) and section_for(p).id == section_id))
             and (zones is None or (section_for(p) and section_for(p).zone_id in zones))
             and (not diameter or p.diameter == diameter)
             and (not grade or (p.grade or "").strip().upper() == grade.strip().upper())]
    items.sort(key=lambda p: (p.album_code or "", p.construct or "", p.element or "", p.position_no or ""))
    if search:
        s = search.strip().lower()
        items = [p for p in items if s in " ".join(str(v or "") for v in (
            p.album_code, p.construct, p.element, p.position_no, p.grade,
            p.material_type.name if p.material_type else None,
            place_path(section_for(p), p.album),
            " ".join(p.album.former_codes or []) if p.album else "")).lower()]
    if only_moving:
        items = [p for p in items if (p.manufactured_weight or 0) or (p.installed_weight or 0)]
    return items


@router.get("/kpi")
def kpi(db: DbDep, user=Depends(current_user)):
    installs = rebar_install_rows(db)
    rows = rebar_view(db, installs)
    k = rebar_kpi(db, rows=rows, installs=installs)
    k["albums"] = len({p.album_code for p in rows if p.album_code})
    k["positions"] = len(rows)
    k["materials"] = db.scalar(select(func.count(MaterialType.id))
                               .where(MaterialType.is_rebar.is_(True))) or 0
    k["shop_records"] = db.scalar(select(func.count(ShopRecord.id))) or 0
    from ..services.excel_history import workbook_entries
    k["shop_records"] += sum(1 for _ in workbook_entries(db, ("rebar_shop",)))
    k["shop_weight"] = k["manufactured"]
    return k


@router.get("/albums")
def albums_summary(db: DbDep, user=Depends(current_user)):
    """Свод по альбомам РД."""
    from collections import defaultdict

    remaining = defaultdict(float)
    summary = defaultdict(lambda: [0, 0.0, 0.0, 0.0, 0.0])
    albums = {}
    for p in rebar_view(db):
        key = (p.album_id, None if p.album_id else p.album_code)
        values = summary[key]
        values[0] += 1
        values[1] += p.planned_weight or 0
        values[2] += p.manufactured_weight or 0
        values[3] += p.installed_weight or 0
        values[4] += p.total_count or 0
        remaining[key] += p.remaining_weight or 0
        if p.album:
            albums[p.album_id] = p.album
    rows = [(*key, *values) for key, values in summary.items()]
    items = []
    for aid, code, cnt, planned, man, inst, pieces in rows:
        a = albums.get(aid)
        items.append({
            "album_code": a.code if a else code, "album_id": aid,
            "work_place_path": place_path(a.section, a) if a else "",
            "name": a.name if a else None,
            "former_codes": (a.former_codes or []) if a else [],
            "section": (a.section.name if a and a.section else None),
            "positions": int(cnt), "pieces": round(float(pieces or 0), 0),
            "planned": round(float(planned or 0), 1),
            "manufactured": round(float(man or 0), 1),
            "installed": round(float(inst or 0), 1),
            "remaining": round(remaining[aid, code], 1),
            "readiness": round(float(inst or 0) / float(planned or 1) * 100, 1) if planned else 0.0,
        })
    items.sort(key=lambda row: row["album_code"] or "")
    return {"items": items,
            "totals": {
                "positions": sum(x["positions"] for x in items),
                "planned": round(sum(x["planned"] for x in items), 1),
                "manufactured": round(sum(x["manufactured"] for x in items), 1),
                "installed": round(sum(x["installed"] for x in items), 1),
                "remaining": round(sum(x["remaining"] for x in items), 1),
            }}


@router.get("/positions")
def positions(db: DbDep, user=Depends(current_user), album_id: int | None = None,
              album_code: str | None = None, section_id: int | None = None,
              diameter: float | None = None, grade: str | None = None,
              search: str | None = None, only_moving: bool = False,
              limit: int = Query(default=100, le=3000), offset: int = 0, zone_id: int | None = None):
    items = _filtered(db, album_id, album_code, section_id, diameter, grade, search, only_moving, zone_id)
    page = items[offset:offset + limit]
    return {
        "items": [position_brief(p) for p in page],
        "total": len(items), "limit": limit, "offset": offset,
        "totals": {
            "planned": round(sum(float(p.planned_weight or 0) for p in items), 1),
            "manufactured": round(sum(float(p.manufactured_weight or 0) for p in items), 1),
            "installed": round(sum(float(p.installed_weight or 0) for p in items), 1),
            "remaining": round(sum(float(p.remaining_weight or 0) for p in items), 1),
            "pieces": round(sum(float(p.total_count or 0) for p in items), 0),
        },
    }


@router.get("/positions/{pid}")
def position_detail(pid: int, db: DbDep, user=Depends(current_user)):
    p = get_or_404(db, RebarPosition, pid, "Позиция свода армирования")
    display = next((row for row in rebar_view(db, position_catalog=True) if row.id == pid), p)
    d = position_brief(display)
    d["count_per_unit"] = p.count_per_unit
    d["source"] = p.source
    d["created_at"] = p.created_at.isoformat() if p.created_at else None
    d["updated_at"] = p.updated_at.isoformat() if p.updated_at else None
    d["album"] = {"id": p.album.id, "code": p.album.code, "name": p.album.name,
                  "former_codes": p.album.former_codes or []} if p.album else None

    shop = list(db.scalars(select(ShopRecord).where(ShopRecord.position_id == pid)
                           .order_by(ShopRecord.record_date.desc()).limit(200)).all())
    d["shop_history"] = [{
        "id": r.id, "date": r.record_date.isoformat(), "count": r.count, "weight": r.weight,
        "source": r.source, "brigade": r.brigade,
        "author": r.created_by.full_name if r.created_by else None,
    } for r in shop]

    details = rebar_install_details()
    installed = db.execute(
        select(details.c.count, details.c.weight, WorkFact)
        .join(WorkFact, WorkFact.id == details.c.fact_id)
        .where(details.c.position_id == pid).order_by(WorkFact.fact_date.desc()).limit(200)
    ).all()
    d["install_history"] = [{
        "fact_id": f.id, "date": f.fact_date.isoformat(), "count": count, "weight": weight,
        "work_type": f.work_type.name if f.work_type else None,
        "foreman": f.foreman.full_name if f.foreman else None,
        "section": f.section.name if f.section else None,
    } for count, weight, f in installed]

    from ..services.excel_history import workbook_entries
    for _, row in workbook_entries(db, ("rebar_shop", "rebar_install"), album_id=p.album_id):
        if not row.catalog or row.catalog.position_id != pid:
            continue
        history = d["shop_history" if row.stream == "rebar_shop" else "install_history"]
        history.append({"id": f"xlsx:{row.id}", "date": row.record_date.isoformat(), "source": "Excel",
                        "count": row.details.get("quantity"), "weight": row.amount,
                        "foreman": row.details.get("foreman")})
    d["totals"] = {
        "shop_records": len(d["shop_history"]),
        "shop_weight": round(display.manufactured_weight, 1),
        "install_records": len(d["install_history"]),
        "install_weight": round(display.installed_weight, 1),
    }
    return d


@router.get("/materials")
def rebar_materials(db: DbDep, user=Depends(current_user)):
    """Материалы «Арматура А500/А240 Ø8–28» (кг)."""
    items = list(db.scalars(select(MaterialType).where(MaterialType.is_rebar.is_(True))
                            .order_by(MaterialType.grade, MaterialType.diameter)).all())
    from collections import defaultdict

    by_type = defaultdict(list)
    for p in rebar_view(db):
        by_type[p.material_type_id].append(p)
    out = []
    for m in items:
        rows = by_type[m.id]
        planned = sum(p.planned_weight or 0 for p in rows)
        man = sum(p.manufactured_weight for p in rows) + (db.scalar(select(func.sum(ShopRecord.weight))
                  .where(ShopRecord.material_type_id == m.id, ShopRecord.position_id.is_(None))) or 0)
        inst = sum(p.installed_weight or 0 for p in rows)
        out.append({
            "id": m.id, "name": m.name, "diameter": m.diameter, "grade": m.grade,
            "weight_per_meter": m.weight_per_meter,
            "planned": round(float(planned), 1), "manufactured": round(float(man), 1),
            "installed": round(float(inst), 1), "remaining": round(sum(p.remaining_weight or 0 for p in rows), 1),
            "is_active": m.is_active,
        })
    return {"items": out, "count": len(out)}


@router.get("/facets")
def facets(db: DbDep, user=Depends(current_user)):
    albums = [{"id": a.id, "code": a.code, "name": a.name,
               "former_codes": a.former_codes or []}
              for a in db.scalars(select(DrawingAlbum).order_by(DrawingAlbum.code)).all()]
    sections = [{"id": s.id, "name": s.name, "is_subobject": s.is_subobject}
                for s in db.scalars(select(Section).where(Section.is_active.is_(True))
                                    .order_by(Section.sort_order)).all()]
    diameters = sorted({float(d) for (d,) in db.execute(
        select(RebarPosition.diameter).where(RebarPosition.diameter.is_not(None)).distinct()) if d})
    grades = sorted({str(g).upper() for (g,) in db.execute(
        select(RebarPosition.grade).where(RebarPosition.grade.is_not(None)).distinct()) if g})
    return {"albums": albums, "sections": sections, "diameters": diameters, "grades": grades}


@router.get("/export")
def export_positions(db: DbDep, user=Depends(current_user), album_id: int | None = None,
                     album_code: str | None = None, section_id: int | None = None,
                     diameter: float | None = None, grade: str | None = None,
                     search: str | None = None, only_moving: bool = False,
                     zone_id: int | None = None):
    items = _filtered(db, album_id, album_code, section_id, diameter, grade, search, only_moving, zone_id)
    rows = [{
        "album_code": p.album.code if p.album else p.album_code,
        "section": section_for(p).name if section_for(p) else "",
        "construct": p.construct, "element": p.element, "position_no": p.position_no,
        "diameter": p.diameter, "grade": p.grade, "length": p.length,
        "total_count": p.total_count, "weight_per_meter": p.weight_per_meter,
        "planned_weight": p.planned_weight, "installed_weight": p.installed_weight,
        "manufactured_weight": p.manufactured_weight,
    } for p in items]
    data = exports.rebar_registry(rows, meta={
        "count": len(rows),
        "planned": round(sum(float(r["planned_weight"] or 0) for r in rows), 1),
        "albums": len({r["album_code"] for r in rows}),
    })
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":
                             f'attachment; filename="{filename("armatura_svod")}"'})


@router.post("/reload")
def reload_rebar(request: Request, db: DbDep, admin=Depends(require_roles(ADMIN))):
    """Перезагрузка свода армирования из новой выгрузки файла (позиции не теряются).

    Обновляются изготовлено/смонтировано/остаток; шифры нормализуются и
    привязываются к альбомам базы по текущему или прежнему шифру.
    """
    stats = load_rebar(db)
    recalc_position_totals(db)
    write_audit(db, action="rebar_reload", user=admin, request=request,
                entity="rebar_position", detail=stats)
    return {"ok": True, "stats": stats}


@router.post("/recalc")
def recalc(request: Request, db: DbDep, admin=Depends(require_roles(ADMIN))):
    """Принудительный пересчёт изготовлено/смонтировано/остаток по всем позициям."""
    n = recalc_position_totals(db)
    write_audit(db, action="rebar_recalc", user=admin, request=request, entity="rebar_position",
                detail={"positions": n})
    return {"ok": True, "positions": n}
