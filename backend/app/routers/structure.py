"""Структура объекта (модуль 3.3): объект, проекты, договоры, дерево зон.

Чтение — всем ролям. Редактор дерева зон и справочных сущностей — инженер/админ
(этап 2). Удаление узла, у которого есть дети или который используется в фактах,
заблокировано (409).
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from datetime import date as _date

from ..audit import write_audit
from ..database import get_db
from ..deps import get_or_404
from ..models import Contract, Organization, Project, Section, Site, User, WorkFact, WorkPlan, Zone
from ..schemas import SiteUpdateIn, ZoneIn
from ..security import ADMIN, EDIT_REF_ROLES, current_user, require_roles

router = APIRouter(tags=["structure"])
DbDep = Annotated[Session, Depends(get_db)]


def site_dict(s: Site, db: Session) -> dict:
    return {
        "id": s.id, "name": s.name, "code": s.code, "address": s.address,
        "customer": s.customer, "general_contractor": s.general_contractor,
        "start_date": s.start_date.isoformat() if s.start_date else None,
        "end_date": s.end_date.isoformat() if s.end_date else None,
        "description": s.description, "is_active": s.is_active,
        "projects": db.scalar(select(func.count(Project.id)).where(Project.site_id == s.id)) or 0,
        "contracts": db.scalar(select(func.count(Contract.id)).where(Contract.site_id == s.id)) or 0,
        "zones": db.scalar(select(func.count(Zone.id)).where(Zone.site_id == s.id)) or 0,
        "sections": db.scalar(select(func.count(Section.id)).where(Section.site_id == s.id)) or 0,
    }


@router.get("/sites")
def list_sites(db: DbDep, user=Depends(current_user)):
    items = list(db.scalars(select(Site).where(Site.is_active.is_(True)).order_by(Site.id)).all())
    return {"items": [site_dict(s, db) for s in items]}


@router.get("/sites/{sid}")
def site_detail(sid: int, db: DbDep, user=Depends(current_user)):
    s = get_or_404(db, Site, sid, "Объект")
    d = site_dict(s, db)
    d["projects"] = [project_dict(p) for p in
                     db.scalars(select(Project).where(Project.site_id == sid).order_by(Project.id))]
    d["contracts"] = [contract_dict(c) for c in
                      db.scalars(select(Contract).where(Contract.site_id == sid).order_by(Contract.id))]
    d["sections"] = [section_dict(x) for x in
                     db.scalars(select(Section).where(Section.site_id == sid)
                                .order_by(Section.sort_order)).all()]
    d["zones"] = zones_tree(db, sid)
    return d


@router.patch("/sites/{sid}")
def update_site(sid: int, payload: SiteUpdateIn, request: Request, db: DbDep,
                admin=Depends(require_roles(ADMIN))):
    """Паспорт площадки: частичное обновление, только администратор, с аудитом."""
    s = get_or_404(db, Site, sid, "Объект")
    fields = payload.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Не передано ни одного поля для обновления")
    if "start_date" in fields and isinstance(fields["start_date"], str):
        fields["start_date"] = _date.fromisoformat(fields["start_date"])
    if "end_date" in fields and isinstance(fields["end_date"], str):
        fields["end_date"] = _date.fromisoformat(fields["end_date"])
    if "name" in fields:
        fields["name"] = (fields["name"] or "").strip()
        if not fields["name"]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Название объекта не может быть пустым")
        dup = db.scalar(select(Site.id).where(Site.name == fields["name"], Site.id != sid))
        if dup:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "Объект с таким названием уже существует")
    before = {k: (getattr(s, k).isoformat() if isinstance(getattr(s, k), _date) else getattr(s, k))
              for k in fields}
    for k, v in fields.items():
        setattr(s, k, v)
    db.commit()
    db.refresh(s)
    after = {k: (v.isoformat() if isinstance(v, _date) else v) for k, v in fields.items()}
    write_audit(db, action="site_update", user=admin, request=request, entity="site",
                entity_id=s.id, detail={"before": before, "after": after})
    return site_dict(s, db)


def project_dict(p: Project) -> dict:
    return {
        "id": p.id, "site_id": p.site_id, "name": p.name, "code": p.code,
        "description": p.description,
        "start_date": p.start_date.isoformat() if p.start_date else None,
        "end_date": p.end_date.isoformat() if p.end_date else None,
        "is_active": p.is_active, "site": p.site.name if p.site else None,
    }


def contract_dict(c: Contract) -> dict:
    """Договор: финансовый учёт не ведётся — только справочные поля (по ТЗ)."""
    return {
        "id": c.id, "number": c.number, "site_id": c.site_id, "project_id": c.project_id,
        "subject": c.subject, "organization": c.organization.name if c.organization else None,
        "organization_id": c.organization_id,
        "signed_at": c.signed_at.isoformat() if c.signed_at else None,
        "valid_until": c.valid_until.isoformat() if c.valid_until else None,
        "note": c.note, "is_active": c.is_active,
        "project": c.project.name if c.project else None,
    }


@router.get("/projects")
def list_projects(db: DbDep, user=Depends(current_user), site_id: int | None = None,
                  active: bool | None = True):
    q = select(Project)
    if site_id:
        q = q.where(Project.site_id == site_id)
    if active is not None:
        q = q.where(Project.is_active.is_(active))
    return {"items": [project_dict(p) for p in db.scalars(q.order_by(Project.id)).all()]}


@router.get("/contracts")
def list_contracts(db: DbDep, user=Depends(current_user), site_id: int | None = None,
                   project_id: int | None = None, active: bool | None = True):
    q = select(Contract)
    if site_id:
        q = q.where(Contract.site_id == site_id)
    if project_id:
        q = q.where(Contract.project_id == project_id)
    if active is not None:
        q = q.where(Contract.is_active.is_(active))
    return {"items": [contract_dict(c) for c in db.scalars(q.order_by(Contract.number)).all()]}


def section_dict(s: Section) -> dict:
    return {
        "id": s.id, "site_id": s.site_id, "name": s.name, "code": s.code,
        "is_subobject": s.is_subobject, "sort_order": s.sort_order,
        "zone": s.zone.name if s.zone else None, "zone_id": s.zone_id,
        "is_active": s.is_active,
    }


@router.get("/sections")
def list_sections(db: DbDep, user=Depends(current_user), site_id: int | None = None,
                  include_subobjects: bool = True):
    q = select(Section).where(Section.is_active.is_(True))
    if site_id:
        q = q.where(Section.site_id == site_id)
    if not include_subobjects:
        q = q.where(Section.is_subobject.is_(False))
    return {"items": [section_dict(s) for s in
                      db.scalars(q.order_by(Section.sort_order, Section.id)).all()]}


# --------------------------------------------------------------------------- #
# дерево зон (редактор — этап 2)
# --------------------------------------------------------------------------- #
def zone_dict(z: Zone, children: list[dict] | None = None, stats: dict | None = None) -> dict:
    d = {
        "id": z.id, "site_id": z.site_id, "parent_id": z.parent_id, "name": z.name,
        "code": z.code, "kind": z.kind, "sort_order": z.sort_order, "is_active": z.is_active,
    }
    if children is not None:
        d["children"] = children
    if stats:
        d.update(stats)
    return d


def zones_tree(db: Session, site_id: int | None = None, with_stats: bool = False) -> list[dict]:
    q = select(Zone)
    if site_id:
        q = q.where(Zone.site_id == site_id)
    zones = list(db.scalars(q.order_by(Zone.sort_order, Zone.id)).all())
    stats: dict[int, dict] = {}
    if with_stats:
        rows = db.execute(select(WorkFact.zone_id, func.count(WorkFact.id),
                                 func.coalesce(func.sum(WorkFact.volume), 0.0))
                          .group_by(WorkFact.zone_id)).all()
        for zid, c, v in rows:
            if zid:
                stats[zid] = {"facts": int(c), "volume": round(float(v or 0), 2)}
    by_parent: dict[int | None, list[Zone]] = {}
    for z in zones:
        by_parent.setdefault(z.parent_id, []).append(z)

    def build(parent_id: int | None) -> list[dict]:
        out = []
        for z in by_parent.get(parent_id, []):
            kids = build(z.id)
            st = stats.get(z.id)
            if kids and st is None and with_stats:
                st = {"facts": sum(k.get("facts", 0) for k in kids),
                      "volume": round(sum(k.get("volume", 0) for k in kids), 2)}
            out.append(zone_dict(z, kids, st))
        return out

    roots = build(None)
    # если дерево привязано к объекту — корни ищем по site
    if not roots:
        all_ids = {z.id for z in zones}
        roots = build(zones[0].parent_id) if zones and zones[0].parent_id not in all_ids else []
    return roots


@router.get("/zones")
def list_zones(db: DbDep, user=Depends(current_user), site_id: int | None = None,
               flat: bool = False, with_stats: bool = False):
    if flat:
        q = select(Zone)
        if site_id:
            q = q.where(Zone.site_id == site_id)
        zones = list(db.scalars(q.order_by(Zone.sort_order, Zone.id)).all())
        return {"items": [zone_dict(z) for z in zones], "count": len(zones)}
    return {"tree": zones_tree(db, site_id, with_stats=with_stats)}


def _ensure_not_used(db: Session, zone_id: int) -> None:
    children = db.scalar(select(func.count(Zone.id)).where(Zone.parent_id == zone_id)) or 0
    facts = db.scalar(select(func.count(WorkFact.id)).where(WorkFact.zone_id == zone_id)) or 0
    plans = db.scalar(select(func.count(WorkPlan.id)).where(WorkPlan.zone_id == zone_id)) or 0
    if children or facts or plans:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Зону нельзя удалить: дочерних узлов — {children}, фактов — {facts}, планов — {plans}. "
            "Перенесите или деактивируйте узел.",
        )


@router.post("/zones", status_code=status.HTTP_201_CREATED)
def create_zone(payload: ZoneIn, request: Request, db: DbDep,
                admin=Depends(require_roles(*EDIT_REF_ROLES))):
    site = db.scalar(select(Site).order_by(Site.id))
    if payload.parent_id:
        parent = get_or_404(db, Zone, payload.parent_id, "Родительская зона")
        site = db.get(Site, parent.site_id) or site
    if not site:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Не определён объект")
    z = Zone(site_id=site.id, parent_id=payload.parent_id, name=payload.name.strip(),
             code=payload.code, kind=payload.kind, sort_order=payload.sort_order)
    db.add(z)
    db.commit()
    db.refresh(z)
    write_audit(db, action="zone_create", user=admin, request=request, entity="zone",
                entity_id=z.id, detail={"name": z.name, "parent_id": z.parent_id})
    return zone_dict(z)


@router.patch("/zones/{zid}")
def update_zone(zid: int, payload: ZoneIn, request: Request, db: DbDep,
                admin=Depends(require_roles(*EDIT_REF_ROLES))):
    z = get_or_404(db, Zone, zid, "Зона")
    if payload.parent_id == z.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Нельзя перенести зону саму в себя")
    if payload.parent_id:
        # защита от цикла: новый родитель не может быть потомком
        cur = db.get(Zone, payload.parent_id)
        seen = set()
        while cur:
            if cur.id == z.id:
                raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                    "Перенос невозможен: образуется цикл в дереве зон")
            if cur.id in seen:
                break
            seen.add(cur.id)
            cur = db.get(Zone, cur.parent_id) if cur.parent_id else None
    before = {"name": z.name, "parent_id": z.parent_id, "code": z.code, "kind": z.kind}
    z.name = payload.name.strip()
    z.parent_id = payload.parent_id
    z.code = payload.code
    z.kind = payload.kind
    z.sort_order = payload.sort_order
    db.commit()
    write_audit(db, action="zone_update", user=admin, request=request, entity="zone",
                entity_id=zid, detail={"before": before, "after": {"name": z.name,
                                                                   "parent_id": z.parent_id}})
    return zone_dict(z)


@router.delete("/zones/{zid}")
def delete_zone(zid: int, request: Request, db: DbDep,
                admin=Depends(require_roles(*EDIT_REF_ROLES))):
    z = get_or_404(db, Zone, zid, "Зона")
    _ensure_not_used(db, zid)
    db.delete(z)
    db.commit()
    write_audit(db, action="zone_delete", user=admin, request=request, entity="zone", entity_id=zid)
    return {"ok": True, "deleted": zid}
