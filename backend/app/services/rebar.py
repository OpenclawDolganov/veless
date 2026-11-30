"""Сервис арматуры: нормализация шифров, серверный пересчёт веса, привязка
записей журнала цеха к позициям свода, пересчёт остатков склада.

Правила (README, docs/ARCHITECTURE.md):
  * шифры альбома нормализуются: «КЖ 15.1» → «КЖ-15.1»;
  * привязка записи цеха к позиции — по ключу шифр+конструктив+элемент+позиция+Ø+марка;
    при ошибочном элементе в файле выполняется повторная попытка БЕЗ элемента,
    если кандидат единственный;
  * вес всегда считает сервер: штуки × длина × вес 1 м;
  * остаток склада = изготовлено цехом − смонтировано линией.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import (
    DrawingAlbum,
    FactRebarItem,
    MaterialType,
    RebarPosition,
    ShopRecord,
    WorkFact,
)

# --------------------------------------------------------------------------- #
# шифры альбомов
# --------------------------------------------------------------------------- #
_CODE_RE = re.compile(r"^\s*([А-ЯA-ZЁ]{1,4})\s*[-–—. ]?\s*(\d+(?:[.,]\d+)?)\s*(.*)$",
                    re.IGNORECASE | re.UNICODE)


def normalize_album_code(raw: str | None) -> str | None:
    """«КЖ 15.1» / «КЖ-15,1» / «кж15.1» → «КЖ-15.1»."""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = _CODE_RE.match(s)
    if not m:
        return re.sub(r"\s+", " ", s).upper()
    prefix, number, tail = m.group(1).upper(), m.group(2).replace(",", "."), (m.group(3) or "").strip()
    tail = re.sub(r"^[-–—. ]+", "", tail)
    out = f"{prefix}-{number}"
    if tail:
        out = f"{out} {tail}"
    return out


def album_codes(db: Session) -> dict[str, DrawingAlbum]:
    """Карта «любой известный шифр (текущий или прежний)» → альбом базы."""
    out: dict[str, DrawingAlbum] = {}
    for a in db.scalars(select(DrawingAlbum)).all():
        for code in [a.code, *(a.former_codes or [])]:
            n = normalize_album_code(code)
            if n:
                out[n] = a
                out.setdefault(n.upper(), a)
    return out


def resolve_album(db: Session, raw_code: str | None) -> DrawingAlbum | None:
    """Привязка шифра из файла к альбому базы по текущему или прежнему шифру."""
    code = normalize_album_code(raw_code)
    if not code:
        return None
    q = select(DrawingAlbum).where(DrawingAlbum.code == code)
    album = db.scalar(q)
    if album:
        return album
    for a in db.scalars(select(DrawingAlbum)).all():
        if code in [normalize_album_code(c) for c in (a.former_codes or [])]:
            return a
    return None


# --------------------------------------------------------------------------- #
# вес
# --------------------------------------------------------------------------- #
def calc_weight(count: float, length: float | None, weight_per_meter: float | None) -> float:
    """Серверный пересчёт веса: штуки × длина × вес 1 м (кг)."""
    if not count:
        return 0.0
    if length is None or weight_per_meter is None:
        return 0.0
    return round(float(count) * float(length) * float(weight_per_meter), 3)


def position_weight(pos: RebarPosition, count: float,
                    length: float | None = None,
                    weight_per_meter: float | None = None) -> float:
    return calc_weight(
        count,
        pos.length if length is None else length,
        pos.weight_per_meter if weight_per_meter is None else weight_per_meter,
    )


def rebar_material_type(db: Session, diameter: float | None, grade: str | None) -> MaterialType | None:
    """Материал «Арматура А500 Ø16» по Ø и классу."""
    if diameter is None and not grade:
        return None
    q = select(MaterialType).where(MaterialType.is_rebar.is_(True))
    if diameter is not None:
        q = q.where(MaterialType.diameter == float(diameter))
    wanted = str(grade or "").strip().upper()
    for mt in db.scalars(q).all():
        if str(mt.grade or "").strip().upper() == wanted:
            return mt
    return None


def ensure_rebar_material(db: Session, diameter: float | None, grade: str | None,
                          weight_per_meter: float | None = None) -> MaterialType | None:
    mt = rebar_material_type(db, diameter, grade)
    if mt:
        return mt
    if diameter is None and not grade:
        return None
    name = f"Арматура {str(grade or '').upper() or '—'} Ø{int(diameter) if diameter else '?'}"
    mt = MaterialType(
        name=name,
        is_rebar=True,
        diameter=float(diameter) if diameter is not None else None,
        grade=str(grade).upper() if grade else None,
        weight_per_meter=weight_per_meter,
    )
    db.add(mt)
    db.flush()
    return mt


# --------------------------------------------------------------------------- #
# привязка журнала цеха к позициям свода
# --------------------------------------------------------------------------- #
@dataclass
class MatchResult:
    position: RebarPosition | None
    linked: bool
    fallback_no_element: bool = False


def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().lower()


def _num(v) -> float | None:
    try:
        return round(float(v), 3) if v is not None else None
    except (TypeError, ValueError):
        return None


def match_position(
    db: Session,
    *,
    album_code: str | None,
    construct: str | None,
    element: str | None,
    position_no: str | None,
    diameter: float | None,
    grade: str | None,
) -> MatchResult:
    """Ключ: шифр + конструктив + элемент + позиция + Ø + марка.

    Сравнение строк выполняется на стороне Python: встроенные LOWER()/UPPER()
    SQLite работают только с ASCII, а данные — кириллические (в PostgreSQL
    поведение иное), поэтому матчинг сделан переносимым между СУБД.

    При ошибочном элементе в файле — повторная попытка без элемента
    (принимаем, только если кандидат единственный).
    """
    code = normalize_album_code(album_code)
    q = select(RebarPosition).where(RebarPosition.is_active.is_(True))
    if code:
        q = q.where(RebarPosition.album_code == code)
    else:
        q = q.where(RebarPosition.album_code.is_(None))
    if diameter is not None:
        q = q.where(RebarPosition.diameter == round(float(diameter), 3))
    if grade:
        q = q.where(RebarPosition.grade == str(grade).strip().upper())

    c = _norm(construct)
    e = _norm(element)
    p = _norm(position_no)
    candidates = list(db.scalars(q).all())

    exact = [x for x in candidates
             if _norm(x.construct) == c and _norm(x.element) == e and _norm(x.position_no) == p]
    if exact:
        return MatchResult(exact[0], True, False)

    if element:
        # повторная попытка без элемента — принимаем единственного кандидата
        relaxed = [x for x in candidates if _norm(x.construct) == c and _norm(x.position_no) == p]
        if len(relaxed) == 1:
            return MatchResult(relaxed[0], True, True)
    return MatchResult(None, False, False)


# --------------------------------------------------------------------------- #
# пересчёт остатков
# --------------------------------------------------------------------------- #
def recalc_position_totals(db: Session, position_ids: set[int] | None = None) -> int:
    """изготовлено (цех) / смонтировано (линия) / остаток по позициям свода."""
    manufactured: dict[int, float] = {}
    q = select(ShopRecord.position_id, func.coalesce(func.sum(ShopRecord.weight), 0.0)).where(
        ShopRecord.position_id.is_not(None)
    )
    if position_ids:
        q = q.where(ShopRecord.position_id.in_(position_ids))
    for pid, w in db.execute(q.group_by(ShopRecord.position_id)).all():
        manufactured[int(pid)] = float(w or 0)

    installed: dict[int, float] = {}
    for pid, _, _, weight, _ in rebar_install_rows(db):
        if pid is not None and (not position_ids or pid in position_ids):
            installed[pid] = installed.get(pid, 0.0) + float(weight or 0)

    ids = set(manufactured) | set(installed) | (position_ids or set())
    updated = 0
    for pid in ids:
        pos = db.get(RebarPosition, int(pid))
        if not pos:
            continue
        pos.manufactured_weight = round(manufactured.get(int(pid), 0.0), 3)
        pos.installed_weight = round(installed.get(int(pid), 0.0), 3)
        updated += 1
    db.commit()
    return updated


def rebar_kpi(db: Session, site_id: int | None = None, *, rows=None, installs=None) -> dict:
    """KPI страницы /rebar: проект / изготовлено / смонтировано / остаток / готовность."""
    installs = rebar_install_rows(db) if installs is None else installs
    rows = rebar_view(db, installs) if rows is None else rows
    planned = sum(p.planned_weight for p in rows if not site_id or (p.album and p.album.site_id == site_id))
    man = float(db.scalar(select(func.coalesce(func.sum(ShopRecord.weight), 0.0))) or 0)
    inst = sum(weight for _, _, _, weight, _ in installs)
    return {
        "planned": round(planned, 1),
        "manufactured": round(man, 1),
        "installed": round(inst, 1),
        "remaining": round(man - inst, 1),
        "readiness": round(inst / planned * 100, 2) if planned else 0.0,
        "manufacture_readiness": round(man / planned * 100, 2) if planned else 0.0,
    }


def rebar_install_details():
    """Keep shift details and fact details, preferring the shift copy for a linked position."""
    from sqlalchemy import exists
    from ..models import ShiftWorkItem, ShiftWorkRebarItem

    shifts = select(ShiftWorkRebarItem.position_id, ShiftWorkItem.album_id,
                    ShiftWorkItem.construction_id, ShiftWorkRebarItem.weight, ShiftWorkRebarItem.count, ShiftWorkItem.fact_id).join(
        ShiftWorkItem, ShiftWorkItem.id == ShiftWorkRebarItem.work_item_id)
    duplicate = exists(select(ShiftWorkRebarItem.id).join(
        ShiftWorkItem, ShiftWorkItem.id == ShiftWorkRebarItem.work_item_id).where(
        ShiftWorkItem.fact_id == FactRebarItem.fact_id,
        ShiftWorkRebarItem.position_id.is_not_distinct_from(FactRebarItem.position_id)))
    facts = select(FactRebarItem.position_id, WorkFact.album_id, WorkFact.construction_id,
                   FactRebarItem.weight, FactRebarItem.count, FactRebarItem.fact_id).join(WorkFact, WorkFact.id == FactRebarItem.fact_id).where(~duplicate)
    return shifts.union_all(facts).subquery()


def rebar_install_rows(db):
    from sqlalchemy import exists
    from ..models import ShiftWorkItem, ShiftWorkRebarItem, WorkType
    from .album_specialty_plan import unit_factor

    details = rebar_install_details().c
    rows = list(db.execute(select(details.position_id, details.album_id, details.construction_id,
                                  details.weight, details.count)))
    # A scoped installation can be reported as a mass without a detailed bar position.
    # Details take precedence over the volume of their parent work.
    with_shift_details = exists(select(ShiftWorkRebarItem.id).join(
        ShiftWorkItem, ShiftWorkItem.id == ShiftWorkRebarItem.work_item_id).where(
        ShiftWorkItem.fact_id == WorkFact.id))
    with_fact_details = exists(select(FactRebarItem.id).where(FactRebarItem.fact_id == WorkFact.id))
    for fact in db.scalars(select(WorkFact).join(WorkType, WorkType.id == WorkFact.work_type_id).where(
        WorkFact.report_id.is_not(None), WorkFact.construction_id.is_not(None),
        WorkType.is_rebar.is_(True), WorkType.is_shop.is_(False), ~with_shift_details, ~with_fact_details,
    )):
        factor = unit_factor(fact.work_type.unit, "rebar")
        if factor:
            rows.append((None, fact.album_id, fact.construction_id, fact.volume * factor, 0))
    return rows


def rebar_view(db, installs=None):
    """Combine detailed specifications with mass plans from the album."""
    from collections import defaultdict
    from ..models import AlbumMaterialItem, AlbumConstructionMember
    from .album_specialty_plan import plan_rows
    from .site_catalog import normalize

    rows = list(db.scalars(select(RebarPosition).where(RebarPosition.is_active.is_(True))))
    detailed = {(p.album_id, normalize(label), p.material_type_id)
                for p in rows if p.material_type_id is not None
                for label in (p.construct, p.element) if label}
    imported_albums = {p.album_id for p in rows}
    scope_rows = defaultdict(list)
    for album, plan, ref, weight in plan_rows(db, "rebar"):
        if plan.construction_id is None and not isinstance(plan, AlbumMaterialItem) and album.id in imported_albums:
            continue
        node = plan.construction
        kind = ref.material_type if isinstance(plan, AlbumMaterialItem) else None
        if (node and kind and (album.id, normalize(node.designation), kind.id) in detailed):
            continue  # The identified specification already represents this material.
        row = RebarPosition(
            id=f"rd:{plan.__tablename__}:{plan.id}", album=album, album_id=album.id, album_code=album.code,
            construct=f"{node.name} · {ref.name}" if node else ref.name, element=node.designation if node else None,
            position_no=None, diameter=kind.diameter if kind else None, grade=kind.grade if kind else None,
            material_type_id=kind.id if kind else None, material_type=kind,
            weight_per_meter=kind.weight_per_meter if kind else None,
            planned_weight=weight, manufactured_weight=0, source="rd", is_active=True,
        )
        rows.append(row)
        scope_rows[album.id, plan.construction_id].append(row.id)

    groups = defaultdict(list)
    if scope_rows:
        for group_id, member_id in db.execute(select(AlbumConstructionMember.group_id, AlbumConstructionMember.member_id)):
            groups[member_id].append(group_id)
    totals = defaultdict(float)
    for pid, aid, cid, weight, _ in (rebar_install_rows(db) if installs is None else installs):
        if pid is not None:
            totals[pid] += weight
        else:
            candidates = scope_rows.get((aid, cid)) or [
                key for gid in groups.get(cid, ()) for key in scope_rows.get((aid, gid), ())]
            if len(candidates) == 1:
                totals[candidates[0]] += weight

    result = []
    for row in rows:
        installed = round(totals[row.id], 3)
        if row.installed_weight == installed:
            result.append(row)
            continue
        kwargs = {col.key: getattr(row, col.key) for col in RebarPosition.__table__.columns}
        kwargs.update(album=row.album, section=row.section, material_type=row.material_type,
                      installed_weight=installed)
        result.append(RebarPosition(**kwargs))
    return result
