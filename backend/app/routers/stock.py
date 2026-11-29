"""Склад: учёт арматуры и арматурных деталей (вкладка «Склад» страницы /rebar).

Остаток = изготовлено цехом (журнал изготовления — ежедневные отчёты
прораба/мастера цеха) − смонтировано линией (арматурные детали в фактах работ
по армированию).

Четыре разреза: по секциям и подобъектам, по альбомам РД, по типу арматуры
(Ø + класс), по каждой позиции. Фильтры: секция, альбом, Ø, класс, поиск,
«только с движением». Клик по строке — детализация (секция → альбомы →
позиции; тип → позиции). Пересчёт — автоматически при каждом изменении
журнала и фактов. Экспорт разреза в Excel с фирменной шапкой.
"""
from __future__ import annotations

from datetime import date as _date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..security import current_user
from ..services import exports, stock
from ..services.xlsx import filename, fmt_date

router = APIRouter(prefix="/rebar/stock", tags=["stock"])
DbDep = Annotated[Session, Depends(get_db)]

CUTS = ("section", "album", "type", "position")


def _filters(section_id: int | None, album_id: int | None, diameter: float | None,
             grade: str | None, search: str | None, only_moving: bool, zone_id: int | None = None) -> dict:
    return {
        "section_id": section_id, "album_id": album_id, "diameter": diameter,
        "grade": grade, "search": search, "only_moving": only_moving, "zone_id": zone_id,
    }


@router.get("/kpi")
def stock_kpi(db: DbDep, user=Depends(current_user), section_id: int | None = None,
              album_id: int | None = None, diameter: float | None = None,
              grade: str | None = None, search: str | None = None,
              only_moving: bool = False, zone_id: int | None = None):
    return stock.kpi(db, _filters(section_id, album_id, diameter, grade, search, only_moving, zone_id))


@router.get("/facets")
def stock_facets(db: DbDep, user=Depends(current_user)):
    return stock.facets(db)


@router.get("/cuts/{cut}")
def stock_cut(cut: str, db: DbDep, user=Depends(current_user),
              section_id: int | None = None, album_id: int | None = None,
              diameter: float | None = None, grade: str | None = None,
              search: str | None = None, only_moving: bool = False,
              with_children: bool = True, zone_id: int | None = None):
    if cut not in CUTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            f"Разрез «{cut}» не найден (доступны: {', '.join(CUTS)})")
    f = _filters(section_id, album_id, diameter, grade, search, only_moving, zone_id)
    fn = stock.BY_CODE[cut]
    if cut in ("section", "type"):
        data = fn(db, f, with_children=with_children)
    else:
        data = fn(db, f)
    data["cut"] = cut
    data["kpi"] = stock.kpi(db, f)
    data["unlinked"] = stock.unlinked(db, {})
    return data


@router.get("/detail")
def stock_detail(db: DbDep, user=Depends(current_user), cut: str = "section",
                 key: str = Query(...), diameter: float | None = None,
                 grade: str | None = None):
    """Детализация строки разреза: секция → альбомы → позиции; тип → позиции."""
    if cut == "section":
        sid = int(key.lstrip("s") or 0)
        albums = stock.by_album(db, {"section_id": sid or None})
        positions = stock.by_position(db, {"section_id": sid or None})
        return {"cut": cut, "key": key, "albums": albums["rows"],
                "positions": positions["rows"][:200], "total": albums["total"]}
    if cut == "album":
        aid = int(key.split("a")[-1] or 0)
        data = stock.by_position(db, {"album_id": aid or None})
        return {"cut": cut, "key": key, "positions": data["rows"][:500], "total": data["total"]}
    if cut == "type":
        # key вида t16-А500
        raw = key[1:] if key.startswith("t") else key
        d, _, g = raw.partition("-")
        data = stock.by_position(db, {"diameter": float(d) if d and d != "0" else None,
                                     "grade": g if g and g != "X" else None})
        return {"cut": cut, "key": key, "positions": data["rows"][:500], "total": data["total"]}
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"Детализация разреза «{cut}» не поддерживается")


@router.get("/export")
def stock_export(db: DbDep, user=Depends(current_user), cut: str = "section",
                 section_id: int | None = None, album_id: int | None = None,
                 diameter: float | None = None, grade: str | None = None,
                 search: str | None = None, only_moving: bool = False, zone_id: int | None = None):
    if cut not in CUTS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Разрез «{cut}» не найден")
    f = _filters(section_id, album_id, diameter, grade, search, only_moving, zone_id)
    fn = stock.BY_CODE[cut]
    data = fn(db, f, with_children=True) if cut in ("section", "type") else fn(db, f)
    blob = exports.stock_export(cut, data, meta={
        "as_of": fmt_date(_date.today()),
        "unlinked": stock.unlinked(db, {}),
    })
    return Response(blob, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":
                             f'attachment; filename="{filename("sklad_armatury_" + cut)}"'})
