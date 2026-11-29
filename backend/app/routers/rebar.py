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
    FactRebarItem,
    MaterialType,
    RebarPosition,
    Section,
    ShopRecord,
    WorkFact,
)
from ..security import ADMIN, current_user, require_roles
from ..services import exports
from ..services.rebar import normalize_album_code, rebar_kpi, recalc_position_totals
from ..services.xlsx import filename

from ..services.work_location import place_path, scoped, section_for

router = APIRouter(prefix="/rebar", tags=["rebar"])
DbDep = Annotated[Session, Depends(get_db)]


def _filtered(db: Session, album_id: int | None, album_code: str | None, section_id: int | None,
              diameter: float | None, grade: str | None, search: str | None,
              only_moving: bool, zone_id: int | None = None) -> list[RebarPosition]:
    q = scoped(select(RebarPosition).where(RebarPosition.is_active.is_(True)), db, RebarPosition,
               section_id=section_id, album_id=album_id, zone_id=zone_id, use_album_parent=True)
    if album_code:
        q = q.where(RebarPosition.album_code == normalize_album_code(album_code))
    if diameter:
        q = q.where(RebarPosition.diameter == diameter)
    if grade:
        grades = {g for (g,) in db.execute(select(RebarPosition.grade)
                                          .where(RebarPosition.grade.is_not(None)).distinct())}
        match = [g for g in grades if str(g).strip().upper() == grade.strip().upper()]
        q = q.where(RebarPosition.grade.in_(match or [grade]))
    items = list(db.scalars(q.order_by(RebarPosition.album_code, RebarPosition.construct,
                                       RebarPosition.element, RebarPosition.position_no)).all())
    if search:
        s = search.strip().lower()
        items = [p for p in items if s in " ".join(str(v or "") for v in (
            p.album_code, p.construct, p.element, p.position_no, p.grade,
            place_path(section_for(p), p.album),
            " ".join(p.album.former_codes or []) if p.album else "")).lower()]
    if only_moving:
        items = [p for p in items if (p.manufactured_weight or 0) or (p.installed_weight or 0)]
    return items


@router.get("/kpi")
def kpi(db: DbDep, user=Depends(current_user)):
    k = rebar_kpi(db)
    k["albums"] = db.scalar(select(func.count(func.distinct(RebarPosition.album_code)))) or 0
    k["positions"] = db.scalar(select(func.count(RebarPosition.id))) or 0
    k["materials"] = db.scalar(select(func.count(MaterialType.id))
                               .where(MaterialType.is_rebar.is_(True))) or 0
    k["shop_records"] = db.scalar(select(func.count(ShopRecord.id))) or 0
    k["shop_weight"] = round(float(db.scalar(
        select(func.coalesce(func.sum(ShopRecord.weight), 0.0))) or 0), 1)
    return k


@router.get("/albums")
def albums_summary(db: DbDep, user=Depends(current_user)):
    """Свод по альбомам РД."""
    from sqlalchemy import case

    raw_code = case((RebarPosition.album_id.is_(None), RebarPosition.album_code), else_=None)
    rows = db.execute(
        select(RebarPosition.album_id, raw_code, func.count(RebarPosition.id),
               func.coalesce(func.sum(RebarPosition.planned_weight), 0.0),
               func.coalesce(func.sum(RebarPosition.manufactured_weight), 0.0),
               func.coalesce(func.sum(RebarPosition.installed_weight), 0.0),
               func.coalesce(func.sum(RebarPosition.total_count), 0.0))
        .where(RebarPosition.is_active.is_(True))
        .group_by(RebarPosition.album_id, raw_code)
    ).all()
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum)).all()}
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
            "remaining": round(float(man or 0) - float(inst or 0), 1),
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
    d = position_brief(p)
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

    installed = db.execute(
        select(FactRebarItem, WorkFact).join(WorkFact, WorkFact.id == FactRebarItem.fact_id)
        .where(FactRebarItem.position_id == pid).order_by(WorkFact.fact_date.desc()).limit(200)
    ).all()
    d["install_history"] = [{
        "fact_id": f.id, "date": f.fact_date.isoformat(), "count": ri.count, "weight": ri.weight,
        "work_type": f.work_type.name if f.work_type else None,
        "foreman": f.foreman.full_name if f.foreman else None,
        "section": f.section.name if f.section else None,
    } for ri, f in installed]

    d["totals"] = {
        "shop_records": len(shop),
        "shop_weight": round(sum(float(r.weight or 0) for r in shop), 1),
        "install_records": len(installed),
        "install_weight": round(sum(float(ri.weight or 0) for ri, _ in installed), 1),
    }
    return d


@router.get("/materials")
def rebar_materials(db: DbDep, user=Depends(current_user)):
    """Материалы «Арматура А500/А240 Ø8–28» (кг)."""
    items = list(db.scalars(select(MaterialType).where(MaterialType.is_rebar.is_(True))
                            .order_by(MaterialType.grade, MaterialType.diameter)).all())
    out = []
    for m in items:
        planned = db.scalar(select(func.coalesce(func.sum(RebarPosition.planned_weight), 0.0))
                            .where(RebarPosition.material_type_id == m.id)) or 0
        man = db.scalar(select(func.coalesce(func.sum(ShopRecord.weight), 0.0))
                        .where(ShopRecord.material_type_id == m.id)) or 0
        inst = db.scalar(select(func.coalesce(func.sum(FactRebarItem.weight), 0.0))
                         .join(WorkFact, WorkFact.id == FactRebarItem.fact_id)
                         .join(RebarPosition, RebarPosition.id == FactRebarItem.position_id)
                         .where(RebarPosition.material_type_id == m.id)) or 0
        out.append({
            "id": m.id, "name": m.name, "diameter": m.diameter, "grade": m.grade,
            "weight_per_meter": m.weight_per_meter,
            "planned": round(float(planned), 1), "manufactured": round(float(man), 1),
            "installed": round(float(inst), 1), "remaining": round(float(man) - float(inst), 1),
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
