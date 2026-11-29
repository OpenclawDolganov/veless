"""Склад арматуры: остаток = изготовлено цехом − смонтировано линией.

Четыре разреза (вкладка «Склад» страницы /rebar):
  1. по секциям и подобъектам;
  2. по альбомам РД;
  3. по типу арматуры (Ø + класс);
  4. по каждой позиции.

Пересчёт выполняется автоматически при каждом изменении журнала цеха и фактов
армирования (агрегаты считаются на лету, кэш не требуется).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    DrawingAlbum,
    FactRebarItem,
    RebarPosition,
    Section,
    ShopRecord,
    WorkFact,
)
from .work_location import place_path, scoped, section_for

EMPTY = {"count": 0.0, "weight": 0.0}


@dataclass
class Row:
    key: str
    title: str
    work_place_path: str = ""
    planned_count: float = 0.0
    planned_weight: float = 0.0
    manufactured_count: float = 0.0
    manufactured_weight: float = 0.0
    installed_count: float = 0.0
    installed_weight: float = 0.0
    positions: int = 0
    children: list["Row"] = field(default_factory=list)

    @property
    def remaining_count(self) -> float:
        return round(self.manufactured_count - self.installed_count, 3)

    @property
    def remaining_weight(self) -> float:
        return round(self.manufactured_weight - self.installed_weight, 3)

    @property
    def install_percent(self) -> float:
        return round(self.installed_weight / self.manufactured_weight * 100, 2) if self.manufactured_weight else 0.0

    @property
    def plan_percent(self) -> float:
        return round(self.installed_weight / self.planned_weight * 100, 2) if self.planned_weight else 0.0

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d.pop("children", None)
        d["remaining_count"] = self.remaining_count
        d["remaining_weight"] = self.remaining_weight
        d["install_percent"] = self.install_percent
        d["plan_percent"] = self.plan_percent
        if self.children:
            d["children"] = [c.as_dict() for c in self.children]
        return d


def _manufactured(db: Session, position_ids: Iterable[int] | None = None) -> dict[int, tuple[float, float]]:
    """position_id → (шт, кг) из журнала цеха."""
    q = (
        select(ShopRecord.position_id, func.coalesce(func.sum(ShopRecord.count), 0.0),
               func.coalesce(func.sum(ShopRecord.weight), 0.0))
        .where(ShopRecord.position_id.is_not(None))
        .group_by(ShopRecord.position_id)
    )
    return {int(pid): (float(c or 0), float(w or 0)) for pid, c, w in db.execute(q).all()}


def _installed(db: Session, position_ids: Iterable[int] | None = None) -> dict[int, tuple[float, float]]:
    """position_id → (шт, кг) смонтировано линией (факты армирования)."""
    q = (
        select(FactRebarItem.position_id, func.coalesce(func.sum(FactRebarItem.count), 0.0),
               func.coalesce(func.sum(FactRebarItem.weight), 0.0))
        .join(WorkFact, WorkFact.id == FactRebarItem.fact_id)
        .where(FactRebarItem.position_id.is_not(None))
        .group_by(FactRebarItem.position_id)
    )
    return {int(pid): (float(c or 0), float(w or 0)) for pid, c, w in db.execute(q).all()}


def _positions(db: Session, filters: dict) -> list[RebarPosition]:
    q = scoped(select(RebarPosition).where(RebarPosition.is_active.is_(True)), db, RebarPosition,
               section_id=filters.get("section_id"), album_id=filters.get("album_id"),
               zone_id=filters.get("zone_id"), use_album_parent=True)
    if filters.get("diameter"):
        q = q.where(RebarPosition.diameter == float(filters["diameter"]))
    if filters.get("grade"):
        # LOWER()/UPPER() в SQLite работают только с ASCII — сопоставление на стороне Python
        wanted = str(filters["grade"]).strip().upper()
        all_grades = {g for (g,) in db.execute(
            select(RebarPosition.grade).where(RebarPosition.grade.is_not(None)).distinct())}
        match = [g for g in all_grades if str(g).strip().upper() == wanted]
        q = q.where(RebarPosition.grade.in_(match or [wanted]))
    rows = list(db.scalars(q.order_by(RebarPosition.album_code, RebarPosition.construct,
                                      RebarPosition.element, RebarPosition.position_no)).all())
    if filters.get("search"):
        s = str(filters["search"]).strip().lower()
        rows = [r for r in rows if s in " ".join(
            str(v or "") for v in (r.album_code, r.construct, r.element, r.position_no, r.grade)
        ).lower()]
    return rows


def _bucket(pos: RebarPosition, man, inst) -> Row:
    mc, mw = man.get(pos.id, (0.0, 0.0))
    ic, iw = inst.get(pos.id, (0.0, 0.0))
    return Row(
        key=str(pos.id),
        title=" · ".join([x for x in [pos.construct, pos.element, pos.position_no] if x]) or f"#{pos.id}",
        planned_count=float(pos.total_count or 0),
        planned_weight=float(pos.planned_weight or 0),
        manufactured_count=mc,
        manufactured_weight=mw,
        installed_count=ic,
        installed_weight=iw,
        positions=1,
    )


def _merge(rows: list[Row]) -> Row:
    out = Row(key="", title="")
    for r in rows:
        out.planned_count += r.planned_count
        out.planned_weight += r.planned_weight
        out.manufactured_count += r.manufactured_count
        out.manufactured_weight += r.manufactured_weight
        out.installed_count += r.installed_count
        out.installed_weight += r.installed_weight
        out.positions += r.positions
    return out


def by_position(db: Session, filters: dict) -> dict:
    man, inst = _manufactured(db), _installed(db)
    rows: list[Row] = []
    for pos in _positions(db, filters):
        r = _bucket(pos, man, inst)
        if filters.get("only_moving") and not (r.manufactured_count or r.installed_count):
            continue
        r.key = str(pos.id)
        r.work_place_path = place_path(section_for(pos), pos.album)
        r.title = (
            f"{(pos.album.code if pos.album else pos.album_code) or '—'} / {pos.construct or '—'} / {pos.element or '—'} / "
            f"поз. {pos.position_no or '—'} / Ø{int(pos.diameter or 0)} {pos.grade or ''}"
        )
        rows.append(r)
    total = _merge(rows)
    return {"rows": [r.as_dict() for r in rows], "total": total.as_dict(), "count": len(rows)}


def by_section(db: Session, filters: dict, with_children: bool = True) -> dict:
    """Разрез «по секциям и подобъектам» (→ альбомы → позиции)."""
    man, inst = _manufactured(db), _installed(db)
    sections = {s.id: s for s in db.scalars(select(Section).where(Section.is_active.is_(True)))}
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum))}
    grouped: dict[str, list[Row]] = {}
    album_grouped: dict[tuple[str, int | None], list[Row]] = {}
    for pos in _positions(db, filters):
        r = _bucket(pos, man, inst)
        if filters.get("only_moving") and not (r.manufactured_count or r.installed_count):
            continue
        section = section_for(pos)
        skey = f"s{section.id if section else 0}"
        grouped.setdefault(skey, []).append(r)
        album_grouped.setdefault((skey, pos.album_id), []).append(r)

    rows = []
    for skey, items in sorted(grouped.items()):
        sid = int(skey[1:])
        sec = sections.get(sid)
        row = _merge(items)
        row.key = skey
        row.title = sec.name if sec else "Без секции (не распределено)"
        row.work_place_path = place_path(sec, None)
        if with_children:
            kids = []
            for (k, album_id), aitems in sorted(album_grouped.items(), key=lambda x: str(x[0][1])):
                if k != skey:
                    continue
                a = albums.get(album_id) if album_id else None
                kid = _merge(aitems)
                kid.key = f"{skey}-a{album_id or 0}"
                kid.work_place_path = place_path(a.section, a) if a else ""
                kid.title = (a.code if a else "Альбом не определён") + (f" — {a.name}" if a and a.name else "")
                kids.append(kid)
            row.children = kids
        rows.append(row)
    total = _merge([r for r in rows])
    return {"rows": [r.as_dict() for r in rows], "total": total.as_dict(), "count": len(rows)}


def by_album(db: Session, filters: dict) -> dict:
    man, inst = _manufactured(db), _installed(db)
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum))}
    grouped: dict[int | None, list[Row]] = {}
    for pos in _positions(db, filters):
        r = _bucket(pos, man, inst)
        if filters.get("only_moving") and not (r.manufactured_count or r.installed_count):
            continue
        grouped.setdefault(pos.album_id, []).append(r)
    rows = []
    for aid, items in sorted(grouped.items(), key=lambda x: (x[0] is None, x[0])):
        a = albums.get(aid) if aid else None
        row = _merge(items)
        row.key = f"a{aid or 0}"
        row.title = a.code if a else "Альбом не определён"
        row.work_place_path = place_path(a.section, a) if a else ""
        if a and a.name:
            row.title += f" — {a.name}"
        if a and a.former_codes:
            row.title += f" (прежние шифры: {', '.join(a.former_codes)})"
        rows.append(row)
    total = _merge(rows)
    return {"rows": [r.as_dict() for r in rows], "total": total.as_dict(), "count": len(rows)}


def by_type(db: Session, filters: dict, with_children: bool = True) -> dict:
    """Разрез «по типу арматуры»: Ø + класс (→ позиции)."""
    man, inst = _manufactured(db), _installed(db)
    grouped: dict[tuple[float | None, str | None], list[Row]] = {}
    for pos in _positions(db, filters):
        r = _bucket(pos, man, inst)
        if filters.get("only_moving") and not (r.manufactured_count or r.installed_count):
            continue
        grouped.setdefault((pos.diameter, (pos.grade or "").upper() or None), []).append(r)
    rows = []
    for (d, g), items in sorted(grouped.items(), key=lambda x: (x[0][1] or "", x[0][0] or 0)):
        row = _merge(items)
        row.key = f"t{d or 0}-{g or 'X'}"
        row.title = f"Арматура {g or '—'} Ø{int(d) if d else '?'}"
        if with_children:
            row.children = items
        rows.append(row)
    total = _merge(rows)
    return {"rows": [r.as_dict() for r in rows], "total": total.as_dict(), "count": len(rows)}


def unlinked(db: Session, filters: dict) -> dict:
    """Выпуск цеха без привязки к позициям свода — показывается отдельно."""
    q = (
        select(
            func.coalesce(func.sum(ShopRecord.count), 0.0),
            func.coalesce(func.sum(ShopRecord.weight), 0.0),
            func.count(ShopRecord.id),
        )
        .where(ShopRecord.linked.is_(False))
    )
    if filters.get("date_from"):
        q = q.where(ShopRecord.record_date >= filters["date_from"])
    if filters.get("date_to"):
        q = q.where(ShopRecord.record_date <= filters["date_to"])
    c, w, n = db.execute(q).one()
    return {"count_pieces": float(c or 0), "weight": round(float(w or 0), 1), "records": int(n or 0)}


def kpi(db: Session, filters: dict | None = None) -> dict:
    filters = filters or {}
    man, inst = _manufactured(db), _installed(db)
    planned_c = planned_w = 0.0
    mc = mw = ic = iw = 0.0
    n = 0
    for pos in _positions(db, filters):
        n += 1
        planned_c += float(pos.total_count or 0)
        planned_w += float(pos.planned_weight or 0)
        a, b = man.get(pos.id, (0.0, 0.0))
        mc += a
        mw += b
        c, d = inst.get(pos.id, (0.0, 0.0))
        ic += c
        iw += d
    u = unlinked(db, filters)
    return {
        "positions": n,
        "planned_count": round(planned_c, 1),
        "planned_weight": round(planned_w, 1),
        "manufactured_count": round(mc + u["count_pieces"], 1),
        "manufactured_weight": round(mw + u["weight"], 1),
        "installed_count": round(ic, 1),
        "installed_weight": round(iw, 1),
        "remaining_count": round(mc + u["count_pieces"] - ic, 1),
        "remaining_weight": round(mw + u["weight"] - iw, 1),
        "install_percent": round(iw / (mw + u["weight"]) * 100, 2) if (mw + u["weight"]) else 0.0,
        "plan_percent": round(iw / planned_w * 100, 2) if planned_w else 0.0,
        "unlinked": u,
    }


def facets(db: Session) -> dict:
    """Значения фильтров: секции, альбомы, Ø, классы."""
    sections = [{"id": s.id, "name": s.name} for s in
                db.scalars(select(Section).where(Section.is_active.is_(True)).order_by(Section.sort_order))]
    albums = [{"id": a.id, "code": a.code, "name": a.name} for a in
              db.scalars(select(DrawingAlbum).order_by(DrawingAlbum.code))]
    diameters = sorted({float(d) for (d,) in db.execute(
        select(RebarPosition.diameter).where(RebarPosition.diameter.is_not(None)).distinct()) if d})
    grades = sorted({str(g).upper() for (g,) in db.execute(
        select(RebarPosition.grade).where(RebarPosition.grade.is_not(None)).distinct()) if g})
    return {"sections": sections, "albums": albums, "diameters": diameters, "grades": grades}


BY_CODE = {
    "position": by_position,
    "section": by_section,
    "album": by_album,
    "type": by_type,
}
