"""Read specialist quantities from the saved RD album plan."""
import re

from sqlalchemy import select

from ..models import AlbumMaterialItem, AlbumWorkItem, DrawingAlbum, WorkType
from .site_catalog import normalize

_MATERIAL_NAMES = {
    "concrete": re.compile(r"(?<![\w-])бетон(?:а|ом|у|ы)?\b"),
    "rebar": re.compile(r"(?<![\w-])арматур(?:а|ы|у|ой|ная деталь)\b"),
}
_UNIT_FACTORS = {
    "concrete": {"м3": 1, "m3": 1},
    "rebar": {"кг": 1, "kg": 1, "т": 1000, "t": 1000},
}


def unit_factor(unit, specialty):
    name = normalize(unit.name if unit else None).replace("³", "3").replace("^", "").replace(" ", "").rstrip(".")
    return _UNIT_FACTORS[specialty].get(name)


def plan_rows(db, specialty):
    """Material quantities take precedence over equivalent work volumes in the same scope."""
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum).where(DrawingAlbum.is_active.is_(True)))}
    materials = select(AlbumMaterialItem).where(AlbumMaterialItem.album_id.in_(albums))
    covered = set()
    for row in db.scalars(materials):
        kind = row.material.material_type
        match = specialty == "rebar" if kind and kind.is_rebar else any(
            _MATERIAL_NAMES[specialty].search(normalize(name))
            for name in (row.material.name, kind.name if kind else None))
        factor = unit_factor(row.unit, specialty)
        if match and factor:
            covered.add((row.album_id, row.construction_id))
            yield albums[row.album_id], row, row.material, row.planned_quantity * factor

    flag = WorkType.is_concrete if specialty == "concrete" else WorkType.is_rebar
    works = select(AlbumWorkItem).join(WorkType, AlbumWorkItem.work_type_id == WorkType.id).where(
        AlbumWorkItem.album_id.in_(albums), AlbumWorkItem.is_active.is_(True), flag.is_(True),
        WorkType.is_shop.is_(False))
    for row in db.scalars(works):
        factor = unit_factor(row.unit or row.work_type.unit, specialty)
        if factor and (row.album_id, row.construction_id) not in covered:
            yield albums[row.album_id], row, row.work_type, row.planned_volume * factor
