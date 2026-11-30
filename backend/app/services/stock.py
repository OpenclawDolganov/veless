"""Изготовление и монтаж арматуры: фактический складской остаток не рассчитывается.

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

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    DrawingAlbum,
    RebarPosition,
    Section,
    ShopRecord,
)
from .work_location import place_path, section_for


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
    remaining_count: float = 0.0
    remaining_weight: float = 0.0
    children: list["Row"] = field(default_factory=list)

    @property
    def install_percent(self) -> float:
        return self.plan_percent

    @property
    def plan_percent(self) -> float:
        return round(self.installed_weight / self.planned_weight * 100, 2) if self.planned_weight else 0.0

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d.pop("children", None)
        d["remaining_count"] = round(self.remaining_count, 3)
        d["remaining_weight"] = round(self.remaining_weight, 3)
        d["stock_weight"] = None
        d["install_percent"] = self.install_percent
        d["plan_percent"] = self.plan_percent
        if self.children:
            d["children"] = [c.as_dict() for c in self.children]
        return d


def _positions(db: Session, filters: dict) -> list[RebarPosition]:
    from .rebar import rebar_view
    from .work_location import zone_branch
    zones = set(zone_branch(db, filters["zone_id"])) if filters.get("zone_id") else None
    rows = [p for p in rebar_view(db)
            if (not filters.get("album_id") or p.album_id == filters["album_id"])
            and (not filters.get("section_id") or (section_for(p) and section_for(p).id == filters["section_id"]))
            and (zones is None or (section_for(p) and section_for(p).zone_id in zones))
            and (not filters.get("diameter") or p.diameter == filters["diameter"])
            and (not filters.get("grade") or (p.grade or "").casefold() == filters["grade"].casefold())
            and (not filters.get("only_moving") or p.manufactured_weight or p.installed_weight)]
    if filters.get("search"):
        s = str(filters["search"]).strip().lower()
        rows = [r for r in rows if s in " ".join(
            str(v or "") for v in (r.album_code, r.construct, r.element, r.position_no, r.grade)
        ).lower()]
    return rows


def _bucket(pos: RebarPosition) -> Row:
    mc, mw = pos.manufactured_count, pos.manufactured_weight
    ic, iw = pos.installed_count, pos.installed_weight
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
        remaining_count=pos.total_count - ic if pos.total_count is not None else 0,
        remaining_weight=pos.remaining_weight or 0,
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
        out.remaining_count += r.remaining_count
        out.remaining_weight += r.remaining_weight
    return out


def by_position(db: Session, filters: dict) -> dict:
    rows: list[Row] = []
    for pos in _positions(db, filters):
        r = _bucket(pos)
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
    sections = {s.id: s for s in db.scalars(select(Section).where(Section.is_active.is_(True)))}
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum))}
    grouped: dict[str, list[Row]] = {}
    album_grouped: dict[tuple[str, int | None], list[Row]] = {}
    for pos in _positions(db, filters):
        r = _bucket(pos)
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
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum))}
    grouped: dict[int | None, list[Row]] = {}
    for pos in _positions(db, filters):
        r = _bucket(pos)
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
    grouped: dict[tuple[float | None, str | None], list[Row]] = {}
    for pos in _positions(db, filters):
        r = _bucket(pos)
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
    if any(filters.get(k) for k in ("album_id", "section_id", "zone_id", "search")):
        return {"count_pieces": 0, "weight": 0, "records": 0}
    if filters.get("diameter"):
        q = q.where(ShopRecord.diameter == filters["diameter"])
    if filters.get("grade"):
        q = q.where(ShopRecord.grade == filters["grade"].upper())
    c, w, n = db.execute(q).one()
    return {"count_pieces": float(c or 0), "weight": round(float(w or 0), 1), "records": int(n or 0)}


def kpi(db: Session, filters: dict | None = None) -> dict:
    filters = filters or {}
    planned_c = planned_w = 0.0
    mc = mw = ic = iw = 0.0
    n = 0
    remaining_c = remaining_w = 0.0
    for pos in _positions(db, filters):
        n += 1
        remaining_c += pos.total_count - pos.installed_count if pos.total_count is not None else 0
        remaining_w += pos.remaining_weight or 0
        planned_c += float(pos.total_count or 0)
        planned_w += float(pos.planned_weight or 0)
        a, b = pos.manufactured_count, pos.manufactured_weight
        mc += a
        mw += b
        c, d = pos.installed_count, pos.installed_weight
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
        "remaining_count": round(remaining_c, 1),
        "remaining_weight": round(remaining_w, 1),
        "stock_weight": None,
        "install_percent": round(iw / planned_w * 100, 2) if planned_w else 0.0,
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
