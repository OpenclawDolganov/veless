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
    q2 = (
        select(FactRebarItem.position_id, func.coalesce(func.sum(FactRebarItem.weight), 0.0))
        .join(WorkFact, WorkFact.id == FactRebarItem.fact_id)
        .where(FactRebarItem.position_id.is_not(None))
    )
    if position_ids:
        q2 = q2.where(FactRebarItem.position_id.in_(position_ids))
    for pid, w in db.execute(q2.group_by(FactRebarItem.position_id)).all():
        installed[int(pid)] = float(w or 0)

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


def rebar_kpi(db: Session, site_id: int | None = None) -> dict:
    """KPI страницы /rebar: проект / изготовлено / смонтировано / остаток / готовность."""
    pq = select(func.coalesce(func.sum(RebarPosition.planned_weight), 0.0))
    if site_id:
        pq = pq.join(DrawingAlbum, DrawingAlbum.id == RebarPosition.album_id).where(
            DrawingAlbum.site_id == site_id
        )
    planned = float(db.scalar(pq) or 0)
    man = float(db.scalar(select(func.coalesce(func.sum(ShopRecord.weight), 0.0))) or 0)
    inst_q = select(func.coalesce(func.sum(FactRebarItem.weight), 0.0)).join(
        WorkFact, WorkFact.id == FactRebarItem.fact_id
    )
    inst = float(db.scalar(inst_q) or 0)
    return {
        "planned": round(planned, 1),
        "manufactured": round(man, 1),
        "installed": round(inst, 1),
        "remaining": round(man - inst, 1),
        "readiness": round(inst / planned * 100, 2) if planned else 0.0,
        "manufacture_readiness": round(man / planned * 100, 2) if planned else 0.0,
    }
