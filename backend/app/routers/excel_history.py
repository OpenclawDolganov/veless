"""Inspect and confirm complete editions of a construction workbook."""
from datetime import date
from pathlib import PurePath
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictFloat, StrictInt, StrictStr

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from ..audit import write_audit
from ..database import get_db
from ..deps import find_work_site
from ..models import DrawingAlbum, ExcelHistoryBatch, ExcelHistoryRow, utcnow
from ..security import EDIT_REF_ROLES, require_roles
from ..services.excel_history import BOOKS, active_branch, overlaps_web, prepare, web_activity
from ..services.work_location import place_path
from ..services import excel_corrections
from ..services.album_pdf_plan import rows_by_album
from ..services.site_catalog import lock_catalog

router = APIRouter(prefix="/imports/history", tags=["imports"])
Db = Annotated[Session, Depends(get_db)]
Editor = Annotated[object, Depends(require_roles(*EDIT_REF_ROLES))]
Reader = Annotated[object, Depends(require_roles(*EDIT_REF_ROLES, allow_page_read=True))]
Book = Literal["concrete", "rebar"]


def workbook(file):
    data = file.file.read(12 * 1024 * 1024 + 1)
    if len(data) > 12 * 1024 * 1024:
        raise HTTPException(413, "Книга должна быть меньше 12 МБ")
    return data


def history_site_id(db, site_id):
    site = find_work_site(db, site_id)
    if site is None:
        if site_id is not None:
            raise HTTPException(404, "Стройплощадка не найдена")
        raise HTTPException(409, "Дерево стройплощадки не настроено: нет записи стройплощадки")
    return site.id


@router.get("/sites")
def import_sites(db: Db, user: Reader):
    """Keep older cached clients working with the site used by the tree."""
    site = find_work_site(db)
    return {"items": [{"id": site.id, "name": site.name}] if site else []}


@router.post("/preview")
def preview(kind: Book, db: Db, user: Editor, file: UploadFile = File(...), site_id: int | None = None):
    site_id = history_site_id(db, site_id)
    summary, _, _, _ = prepare(db, site_id, kind, workbook(file))
    return summary


def lock_history(db):
    lock_catalog(db)
    if db.bind.dialect.name == "postgresql":
        db.execute(text("LOCK TABLE excel_history_batches IN SHARE ROW EXCLUSIVE MODE"))


@router.post("/apply")
def apply(kind: Book, token: str, request: Request, db: Db, user: Editor, file: UploadFile = File(...),
          accept_issues: bool = False, confirm_mapping: bool = False, site_id: int | None = None,
          confirm_discard_corrections: bool = False):
    data = workbook(file)
    lock_history(db)
    site_id = history_site_id(db, site_id)
    summary, accepted, batch, checksum = prepare(db, site_id, kind, data)
    if token != summary["token"]:
        raise HTTPException(409, "Данные изменились. Повторите предпросмотр.")
    if summary["unchanged"]:
        return {"revision": batch.revision, "unchanged": True}
    if not summary["can_apply"]:
        raise HTTPException(422, "На «Своде» и в каждом непустом журнале нужна хотя бы одна строка для загрузки")
    if summary["not_carried_corrections"] and not confirm_discard_corrections:
        raise HTTPException(409, "Сверьте ручные правки, которые не совпали с новой книгой, и подтвердите замену.")
    if not confirm_mapping:
        raise HTTPException(422, "Подтвердите соответствие шифров альбомам и секциям")
    if summary["issues"] and not accept_issues:
        raise HTTPException(422, "Подтвердите загрузку без спорных строк")
    if batch:
        db.execute(delete(ExcelHistoryRow).where(ExcelHistoryRow.batch_id == batch.id))
        batch.revision += 1
    else:
        batch = ExcelHistoryBatch(site_id=site_id, kind=kind, revision=1)
        db.add(batch)
    batch.filename = PurePath((file.filename or "report.xlsx").replace("\\", "/")).name[:255]
    batch.digest = checksum
    batch.issues = summary["issues"]
    batch.applied_by_id = user.id
    batch.applied_at = utcnow()
    db.flush()
    for row in accepted:
        v = row["values"]
        correction = row.get("correction") or {}
        original = correction.get("original")
        effective = correction.get("effective")
        details = v | {"plan_row": row.get("plan_row")}
        if original:
            # The carried correction still refers to an unchanged source row. If
            # Excel moved the matched plan, prefer the new index unless the edit
            # explicitly changed the link.
            effective_details = effective["details"]
            if effective_details.get("plan_row") == original["details"].get("plan_row"):
                effective_details = effective_details | {"plan_row": details["plan_row"]}
            elif effective_details.get("plan_row") is not None:
                # A reassigned fact can still carry its corrected dimensions,
                # but a row-number reference is not portable to a new edition.
                effective_details = effective_details | {"plan_row": None}
            original = original | {"details": details}
            details = effective_details
        db.add(ExcelHistoryRow(
            batch_id=batch.id, album_id=row["album_id"], stream=row["stream"], sheet=row["sheet"],
            row_no=row["row_no"], record_date=date.fromisoformat(details["day"]) if details.get("day") else None,
            amount=effective["amount"] if effective else v[BOOKS[kind][row["stream"]].amount] or 0,
            details=details, original_values=original, is_excluded=bool(effective and effective["excluded"]),
        ))
    from ..services.workbook_catalog import bind_rows
    bind_rows(db)
    write_audit(db, action="excel_history_apply", user=user, request=request, entity="excel_history",
                entity_id=batch.id, detail={"site_id": site_id, "kind": kind, "revision": batch.revision,
                "filename": batch.filename, "sha256": checksum, "rows": len(accepted),
                "excluded": len(batch.issues), "previous_rows": summary["previous_rows"],
                "discarded_corrections": summary["unmatched_corrections"]})
    return {"revision": batch.revision, "unchanged": False, "rows": len(accepted)}


@router.get("")
def journal(kind: Book, db: Db, user: Reader, album_id: int | None = None, stream: str | None = None,
            offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), site_id: int | None = None):
    site_id = history_site_id(db, site_id)
    batch = db.scalar(select(ExcelHistoryBatch).where(ExcelHistoryBatch.site_id == site_id,
                                                     ExcelHistoryBatch.kind == kind))
    if not batch:
        return {"batch": None, "rows": [], "count": 0}
    statement = select(ExcelHistoryRow).where(ExcelHistoryRow.batch_id == batch.id)
    if album_id is not None:
        statement = statement.where(ExcelHistoryRow.album_id == album_id)
    if stream:
        statement = statement.where(ExcelHistoryRow.stream == stream)
    count = db.scalar(select(func.count()).select_from(statement.subquery()))
    rows = list(db.scalars(statement.order_by(ExcelHistoryRow.stream, ExcelHistoryRow.row_no).offset(offset).limit(limit)))
    aids = {r.album_id for r in rows}
    albums = {a.id: a for a in db.scalars(select(DrawingAlbum).where(DrawingAlbum.id.in_(aids)))}
    activity = web_activity(db, site_id, albums) if rows else {}
    published = rows_by_album(db, aids) if aids else {}
    return {
        "batch": {"revision": batch.revision, "filename": batch.filename, "applied_at": batch.applied_at,
                  "issues": batch.issues},
        "rows": [{"id": r.id, "album_id": r.album_id, "version": excel_corrections.version(r, batch),
                  "excluded": bool(r.is_excluded), "original": r.original_values, "stream": r.stream, "sheet": r.sheet, "row_no": r.row_no, "date": r.record_date,
                  "path": place_path(albums[r.album_id].section, albums[r.album_id]),
                  "amount": r.amount, "details": r.details, "active": active_branch(albums[r.album_id]),
                  "pdf_plan": r.album_id in published and r.stream.endswith("_plan"),
                  "web_overlap": bool(r.record_date and active_branch(albums[r.album_id]) and
                                      overlaps_web(activity, r.stream, r.record_date, albums[r.album_id]))}
                 for r in rows],
        "count": count,
        "fields": {s: excel_corrections.fields(spec) for s, spec in BOOKS[kind].items()},
    }


class CorrectionIn(BaseModel):
    version: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=1, max_length=500)
    values: dict[str, StrictStr | StrictInt | StrictFloat | None] = Field(default_factory=dict, max_length=30)
    excluded: bool | None = None


@router.patch("/albums/{aid}/rows/{rid}")
def correct_row(aid: int, rid: int, body: CorrectionIn, request: Request, db: Db, user: Editor):
    lock_history(db)
    row = db.get(ExcelHistoryRow, rid)
    if row is None or row.album_id != aid:
        raise HTTPException(404, "Строка книги не найдена в альбоме.")
    batch = db.get(ExcelHistoryBatch, row.batch_id)
    if body.version != excel_corrections.version(row, batch):
        raise HTTPException(409, "Строка изменилась. Обновите журнал Excel.")
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(422, "Укажите причину правки или исключения.")
    before, after = excel_corrections.update(db, batch, row, body.values, body.excluded)
    if before != after:
        write_audit(db, action="excel_history_correct", user=user, request=request,
                    entity="excel_history_row", entity_id=rid, detail={
                        "batch_id": batch.id, "revision": batch.revision, "album_id": aid,
                        "sheet": row.sheet, "row_no": row.row_no, "reason": reason,
                        "before": before, "after": after}, commit=False)
    db.commit()
    return {"ok": True}
