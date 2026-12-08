"""Identify the current PDF plan and compare it with workbook positions."""
from collections import defaultdict

from sqlalchemy import select

from ..models import AlbumRdPublication
from ..rd.normalize import canon_mark
from .catalog_identity import material_identity, steel_class
from .site_catalog import normalize
from .workbook_catalog import construction_mark


def rows_by_album(db, album_ids=None):
    query = select(AlbumRdPublication)
    if album_ids is not None:
        query = query.where(AlbumRdPublication.album_id.in_(album_ids))
    return {publication.album_id: row_ids(publication) for publication in db.scalars(query)}


def row_ids(publication):
    rows = defaultdict(set)
    if publication:
        for entry in publication.options.get("pdf_plan_rows", publication.managed):
            rows[entry["kind"]].add(entry["id"])
    return rows


def scope_key(label):
    return normalize(canon_mark(construction_mark(label or "")))


def intersects(details, family, scope, *, material=None, steel=None, material_id=None, excel_material_id=None):
    mark = scope_key(details.get("position" if family == "concrete" else "element"))
    if scope and mark and scope != mark:
        return False
    if material_id is not None and material_id == excel_material_id:
        return True
    if family == "concrete":
        return not material or not details.get("grade") or material_identity(material) == material_identity(
            f"Бетон {details['grade']}")
    return not steel or not details.get("grade") or not details.get("diameter") or steel == (
        steel_class(details["grade"]), details["diameter"])


def forget_rows(publication, kind, ids):
    if publication is None:
        return
    publication.managed = [row for row in publication.managed
                           if row["kind"] != kind or row["id"] not in ids]
    if "pdf_plan_rows" in publication.options:
        publication.options = {**publication.options,
            "pdf_plan_rows": [row for row in publication.options["pdf_plan_rows"]
                              if row["kind"] != kind or row["id"] not in ids]}
