"""Своды по бетону (вкладка «Свод» файла заказчика) — страница /concrete."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..database import get_db
from ..deps import get_or_404
from ..models import ConcreteStructure, DrawingAlbum, Section, User, WorkFact, WorkType
from ..security import ADMIN, EDIT_REF_ROLES, current_user, require_roles
from ..audit import write_audit
from ..services.concrete import recalc_poured, unallocated_volume
from ..services.work_location import place_path, scoped, section_for
from ..services.rebar import normalize_album_code
from ..services.exports import concrete_registry
from ..services.xlsx import filename

router = APIRouter(prefix="/concrete", tags=["concrete"])
DbDep = Annotated[Session, Depends(get_db)]


def cs_dict(c: ConcreteStructure) -> dict:
    poured = c.poured_volume or 0.0
    section = section_for(c)
    return {
        "id": c.id, "album_id": c.album_id, "album_code": c.album.code if c.album else c.album_code,
        "album_name": c.album.name if c.album else None,
        "section_id": section.id if section else None, "section": section.name if section else None,
        "work_place_path": place_path(section, c.album),
        "name": c.name, "element": c.element, "mark": c.mark,
        "volume": c.volume, "works_count": c.works_count,
        "poured_volume": round(float(poured), 2),
        "percent": round(poured / c.volume * 100, 1) if c.volume else 0.0,
        "work_type": c.work_type_id,
        "source": c.source, "is_active": c.is_active,
    }


def _code_variants(raw: str | None) -> set[str]:
    """Нормализованные варианты шифра: «КЖ 15,1» / «КЖ-15-1» / «кж15.1» → {«кж-15.1»}."""
    if not raw or not str(raw).strip():
        return set()
    out = set()
    for v in (str(raw), str(raw).replace("-", "."), str(raw).replace("–", ".")):
        n = normalize_album_code(v)
        if n:
            out.add(n.lower())
    return out


def _structures(db, album_id=None, section_id=None, zone_id=None, search=None, only_incomplete=False):
    q = scoped(select(ConcreteStructure).where(ConcreteStructure.is_active.is_(True)), db,
               ConcreteStructure, album_id=album_id, section_id=section_id, zone_id=zone_id,
               use_album_parent=True)
    items = list(db.scalars(q.order_by(ConcreteStructure.album_code, ConcreteStructure.id)).all())
    if search:
        s = search.strip().lower()
        norm = _code_variants(search)

        def _hit(c: ConcreteStructure) -> bool:
            text = " ".join(str(v or "") for v in (
                c.album_code, c.album.name if c.album else None, c.name, c.element, c.mark,
                place_path(section_for(c), c.album))).lower()
            if s in text:
                return True
            if not norm:
                return False
            codes = [c.album_code]
            if c.album:
                codes += [c.album.code, *(c.album.former_codes or [])]
            return any(_code_variants(x) & norm for x in codes)

        items = [c for c in items if _hit(c)]
    if only_incomplete:
        items = [c for c in items if (c.poured_volume or 0) < (c.volume or 0)]
    return items


@router.get("")
def concrete_list(db: DbDep, user=Depends(current_user), album_id: int | None = None,
                  section_id: int | None = None, search: str | None = None,
                  only_incomplete: bool = False, limit: int = Query(default=500, le=5000),
                  offset: int = 0, zone_id: int | None = None):
    items = _structures(db, album_id, section_id, zone_id, search, only_incomplete)[offset:offset + limit]
    total = len(items)
    return {
        "items": [cs_dict(c) for c in items],
        "count": total,
        "totals": {
            "volume": round(sum(float(c.volume or 0) for c in items), 2),
            "poured": round(sum(float(c.poured_volume or 0) for c in items), 2),
            "works": int(sum(int(c.works_count or 1) for c in items)),
        },
    }


@router.get("/summary")
def concrete_summary(db: DbDep, user=Depends(current_user), by: str = "album"):
    """Свод: объёмы бетонирования по альбомам РД или секциям."""
    rows = db.scalars(select(ConcreteStructure).where(ConcreteStructure.is_active.is_(True))).all()
    if by == "section":
        key = lambda c: (section_for(c).id, section_for(c).name) if section_for(c) else (None, "Без секции")
    else:
        key = lambda c: (c.album_id, (c.album.code if c.album else c.album_code) or "Без альбома")
    agg: dict = {}
    for c in rows:
        k, title = key(c)
        a = agg.setdefault(k, {"id": k, "title": title, "structures": 0, "works": 0,
                               "volume": 0.0, "poured": 0.0})
        a["structures"] += 1
        a["works"] += int(c.works_count or 1)
        a["volume"] += float(c.volume or 0)
        a["poured"] += float(c.poured_volume or 0)
    items = []
    for a in agg.values():
        a["volume"] = round(a["volume"], 2)
        a["poured"] = round(a["poured"], 2)
        a["remaining"] = round(a["volume"] - a["poured"], 2)
        a["percent"] = round(a["poured"] / a["volume"] * 100, 1) if a["volume"] else 0.0
        items.append(a)
    items.sort(key=lambda x: x["title"])
    return {
        "by": by,
        "unallocated": unallocated_volume(db, rows),
        "items": items,
        "totals": {
            "structures": sum(x["structures"] for x in items),
            "works": sum(x["works"] for x in items),
            "volume": round(sum(x["volume"] for x in items), 2),
            "poured": round(sum(x["poured"] for x in items), 2),
            "remaining": round(sum(x["remaining"] for x in items), 2),
            "percent": round(sum(x["poured"] for x in items) / sum(x["volume"] for x in items) * 100, 1)
            if sum(x["volume"] for x in items) else 0.0,
        },
    }


@router.get("/export")
def concrete_export(db: DbDep, user=Depends(current_user), album_id: int | None = None,
                    section_id: int | None = None, zone_id: int | None = None,
                    search: str | None = None, only_incomplete: bool = False):
    items = _structures(db, album_id, section_id, zone_id, search, only_incomplete)
    rows = [{
        "album_code": c.album.code if c.album else c.album_code, "section": section_for(c).name if section_for(c) else "",
        "name": c.name, "element": c.element, "mark": c.mark, "volume": c.volume,
        "poured_volume": c.poured_volume,
    } for c in items]
    data = concrete_registry(rows, meta={
        "structures": len(items),
        "works": sum(int(c.works_count or 1) for c in items),
        "volume": round(sum(float(c.volume or 0) for c in items), 2),
    })
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename("beton_svod")}"'},
    )


@router.post("/reload")
def concrete_reload(db: DbDep, admin=Depends(require_roles(ADMIN))):
    """Повторная загрузка свода из файла (идемпотентно)."""
    from ..load_concrete import load_concrete

    stats = load_concrete(db)
    stats["poured"] = recalc_poured(db)
    return {"ok": True, "stats": stats}


@router.post("/recalc")
def concrete_recalc(db: DbDep, user=Depends(require_roles(*EDIT_REF_ROLES))):
    """Пересчёт «уложено» по фактам бетонных работ (инженер/админ)."""
    stats = recalc_poured(db)
    write_audit(db, action="concrete_recalc", user=user, entity="concrete", detail=stats)
    return {"ok": True, **stats}
