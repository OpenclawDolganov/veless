"""Inspect and confirm complete editions of a construction workbook."""
from datetime import date
from pathlib import PurePath
from typing import Annotated, Literal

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


@router.post("/apply")
def apply(kind: Book, token: str, request: Request, db: Db, user: Editor, file: UploadFile = File(...),
          accept_issues: bool = False, confirm_mapping: bool = False, site_id: int | None = None):
    data = workbook(file)
    # Serialize concurrent editions. Row links follow their album even if the tree moves.
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    elif db.bind.dialect.name == "postgresql":
        from ..services.site_catalog import lock_catalog
        lock_catalog(db)
        db.execute(text("LOCK TABLE excel_history_batches IN SHARE ROW EXCLUSIVE MODE"))
    site_id = history_site_id(db, site_id)
    summary, accepted, batch, checksum = prepare(db, site_id, kind, data)
    if token != summary["token"]:
        raise HTTPException(409, "Данные изменились. Повторите предпросмотр.")
    if summary["unchanged"]:
        return {"revision": batch.revision, "unchanged": True}
    if not summary["can_apply"]:
        raise HTTPException(422, "На «Своде» и в каждом непустом журнале нужна хотя бы одна строка для загрузки")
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
        db.add(ExcelHistoryRow(
            batch_id=batch.id, album_id=row["album_id"], stream=row["stream"], sheet=row["sheet"],
            row_no=row["row_no"], record_date=date.fromisoformat(v["day"]) if v["day"] else None,
            amount=v[BOOKS[kind][row["stream"]].amount] or 0, details=v | {"plan_row": row.get("plan_row")},
        ))
    from ..services.workbook_catalog import bind_rows
    bind_rows(db)
    write_audit(db, action="excel_history_apply", user=user, request=request, entity="excel_history",
                entity_id=batch.id, detail={"site_id": site_id, "kind": kind, "revision": batch.revision,
                "filename": batch.filename, "sha256": checksum, "rows": len(accepted),
                "excluded": len(batch.issues), "previous_rows": summary["previous_rows"]})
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
    return {
        "batch": {"revision": batch.revision, "filename": batch.filename, "applied_at": batch.applied_at,
                  "issues": batch.issues},
        "rows": [{"stream": r.stream, "sheet": r.sheet, "row_no": r.row_no, "date": r.record_date,
                  "path": place_path(albums[r.album_id].section, albums[r.album_id]),
                  "amount": r.amount, "details": r.details, "active": active_branch(albums[r.album_id]),
                  "web_overlap": bool(r.record_date and active_branch(albums[r.album_id]) and
                                      overlaps_web(activity, r.stream, r.record_date, albums[r.album_id]))}
                 for r in rows],
        "count": count,
    }
