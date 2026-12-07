"""RD publication writes to the shared album plan, not a second catalog."""
from collections import Counter
from decimal import Decimal
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pymupdf
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import (
    AlbumConstruction, AlbumMaterialItem, AlbumRdPublication, AlbumWorkItem, AuditLog, DrawingAlbum,
    ExcelHistoryBatch, ExcelHistoryRow, Material, Section, Site, Unit, WorkbookCatalogLink, WorkType,
)
from app.rd import repository as staging
from app.rd.pipeline import parse_document
from app.rd.router import router as rd_router
from app.rd.schemas import DetailSketch
from app.rd.worker import render_sketch
from app.routers import work_places
from app.security import current_user
from app.services.concrete import concrete_view
from app.services.rebar import rebar_view
from app.services.workbook_catalog import bind_rows

from test_golden import SAMPLE


@pytest.fixture(scope="module")
def parsed():
    return parse_document(SAMPLE)


def save_revision(document, status, *, sha=None):
    with staging.connection(write=True) as store:
        rid = store.execute("INSERT INTO rd_revision(filename,file_sha256) VALUES (?,?)",
                            (document.filename, sha or document.file_sha256)).lastrowid
        staging.persist(store, rid, document)
        store.execute("UPDATE rd_revision SET status=? WHERE id=?", (status, rid))
    return rid


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("RD_DATA_DIR", str(tmp_path / "rd"))
    staging.initialize(staging.root())
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Site(id=1, name="Тестовый объект"))
        db.add(Unit(id=1, name="м3"))
        db.add(Unit(id=2, name="кг"))
        db.add(Unit(id=3, name="шт"))
        db.add(WorkType(id=1, name="Бетонирование", unit_id=1, is_concrete=True))
        db.add(Material(id=1, name="Бетон B30", unit_id=1))
        db.add(DrawingAlbum(id=1, site_id=1, code="КЖ-44", kind="КЖ"))
        db.add(DrawingAlbum(id=2, site_id=1, code="КЖ-48", kind="КЖ"))
        db.commit()
    role = SimpleNamespace(id=1, username="test", effective_role="engineer")

    def local_db():
        with Session(engine, autoflush=False) as db:
            yield db

    app = FastAPI()
    app.include_router(work_places.router, prefix="/api")
    app.include_router(rd_router, prefix="/api")
    app.dependency_overrides[get_db] = local_db
    app.dependency_overrides[current_user] = lambda: role
    with TestClient(app) as api:
        yield api, engine, role
    engine.dispose()


def route(revision, action, album=1):
    return f"/api/work-places/albums/{album}/rd-import/{revision}/{action}"


def test_approved_pdf_populates_shared_tabs_and_summaries(env, parsed):
    api, engine, role = env
    doc = parsed.model_copy(deep=True)
    concrete = next(t for s in doc.sheets for t in s.tables if t.kind == "spec_concrete")
    # Two structures with one declared volume: the plan must not scale the volume by the count.
    concrete.rows[0].qty = Decimal("2")
    concrete.rows[0].unit = "шт"
    for s in doc.sheets:
        for t in s.tables:
            for row in t.rows:
                row.verified = True
    revision = save_revision(doc, "review")
    with staging.connection(write=True) as store, pymupdf.open(SAMPLE) as pdf:
        detail = store.execute("""SELECT d.id,d.sheet_id,d.payload_json FROM rd_detail d
                                  JOIN rd_sheet s ON s.id=d.sheet_id WHERE s.revision_id=?
                                  AND s.sheet_no=3 AND d.pos='Д5'""", (revision,)).fetchone()
        sketch = DetailSketch.model_validate_json(detail["payload_json"])
        staging.link_sketch(store, detail["sheet_id"], detail["id"], sketch.sketch_bbox,
                            render_sketch(pdf[sketch.prov.page], sketch.sketch_bbox))
    sketches_url = "/api/work-places/albums/1/rd-sketches"
    assert api.get(sketches_url).json() == []
    opts = {"concrete_work_id": 1}
    assert api.post(route(revision, "preview"), json=opts).status_code == 409
    with staging.connection(write=True) as store:
        store.execute("UPDATE rd_revision SET status='committed' WHERE id=?", (revision,))
    for bad in ("foreman", "manager"):
        role.effective_role = bad
        assert api.post(route(revision, "preview"), json=opts).status_code == 403
        assert api.post(route(revision, "apply"), json={"token": "0" * 64}).status_code == 403
    role.effective_role = "engineer"
    assert api.post(route(revision, "preview", 2), json=opts).status_code == 409
    pending = api.post(route(revision, "preview"), json=opts).json()
    assert pending["can_apply"], pending
    assert pending["excluded"]["uncertain"] and pending["excluded"]["assembly_detail"] == 3
    assert {row["kind"] for row in pending["rows"]} == {"constructions", "materials", "works"}
    assert api.post(route(revision, "apply"), json=dict(opts, token="0" * 64)).status_code == 409
    with Session(engine) as db:
        assert not db.scalar(select(func.count(AlbumMaterialItem.id)))
    saved = api.post(route(revision, "apply"), json=dict(opts, token=pending["token"]))
    assert saved.status_code == 200, saved.text
    item, = api.get(sketches_url).json()
    assert (item["pos"], item["sheet_no"], item["revision"]) == ("Д5", 3, "00")
    assert api.get(sketches_url.replace("/1/", "/2/")).json() == []
    again = api.post(route(revision, "apply"), json=dict(opts, token=pending["token"])).json()
    assert again["already_applied"] is True
    role.effective_role = "admin"
    assert api.post(route(revision, "preview"), json=opts).json()["already_applied"] is True
    data = api.get("/api/work-places/albums/1").json()
    assert data["concrete_volume"] == 579.17
    assert data["rebar_positions"] and data["rebar_planned"] > 0
    assert data["boq"] and data["materials"] and data["constructions"]
    with Session(engine) as db:
        count = Counter((p.material_id, p.construction_id) for p in db.scalars(select(AlbumMaterialItem)))
        assert max(count.values()) == 1
        assert db.scalar(select(func.count(AlbumRdPublication.album_id))) == 1
        assert db.scalar(select(func.count(AuditLog.id)).where(AuditLog.action == "album_rd_import")) == 1
        assert db.scalar(select(func.count(Material.id)).where(Material.name.ilike("Бетон%"))) == 1
        assert sum(row.volume for row in concrete_view(db)[0]) == pytest.approx(579.17)
        assert sum(row.planned_weight for row in rebar_view(db)) == pytest.approx(data["rebar_planned"], abs=0.05)
        couplers = {p.material.name: p.planned_quantity for p in db.scalars(select(AlbumMaterialItem))
                    if p.material.name.startswith("Муфта")}
        assert couplers["Муфта Мф2 Ø25"] == 176 and couplers["Муфта Мф2 Ø28"] == 1746
        embedded = {p.material.name.split(":", 1)[0]: p.planned_quantity
                    for p in db.scalars(select(AlbumMaterialItem)) if p.material.name.startswith("Закладная Зд1")}
        assert embedded == {"Закладная Зд1 · 1": 1, "Закладная Зд1 · 2": 5}
        assert not any(p.material.name.startswith("Анкерный блок") for p in db.scalars(select(AlbumMaterialItem)))


def test_publish_with_errors_then_manage_album_comments(env, parsed):
    api, _, role = env
    rid = save_revision(parsed, "review")
    comments = "/api/work-places/albums/1/rd-comments"
    revision = f"/api/rd/revisions/{rid}"
    errors = api.get("/api/rd/issues", params={"revision_id": rid, "severity": "error"}).json()
    open_errors = {row["id"] for row in errors if not row["resolved"]}
    assert open_errors
    assert api.get(comments).json() == []
    assert api.post(f"{revision}/commit").status_code == 409
    for sheet in api.get(f"{revision}/sheets").json():
        assert api.post(f"/api/rd/sheets/{sheet['id']}/accept").status_code == 200
    assert api.post(f"{revision}/commit").json()["status"] == "committed"
    assert {row["id"] for row in api.get(comments).json() if not row["resolved"]} == open_errors
    assert api.post(f"{revision}/commit").status_code == 200
    assert api.get(f"{revision}/export.xlsx", params={"order_only": True}).status_code == 409
    first = sorted(open_errors)[0]
    url = f"{comments}/{first}"
    assert api.patch(url.replace("/albums/1/", "/albums/2/"), json={"note": "Правка"}).status_code == 404
    role.effective_role = "foreman"
    assert api.get(comments).status_code == 403
    assert api.patch(url, json={"note": "Правка"}).status_code == 403
    assert api.delete(url).status_code == 403
    role.effective_role = "engineer"
    updated = api.patch(url, json={"note": "Сверено с исходным листом"}).json()
    assert not updated["resolved"] and updated["resolution_note"] == "Сверено с исходным листом"
    for issue_id in open_errors:
        assert api.delete(f"{comments}/{issue_id}").json()["resolved"]
    assert api.delete(url).status_code == 200
    closed = next(row for row in api.get(comments).json() if row["id"] == first)
    assert closed["message"] == updated["message"] and closed["resolution_note"] == updated["resolution_note"]
    assert api.get(revision).json()["issue_counts"].get("error", 0) == 0
    assert api.get(f"{revision}/export.xlsx", params={"order_only": True}).status_code == 200
    with staging.connection() as store:
        actions = store.execute("SELECT action FROM rd_audit WHERE entity_id=? AND action LIKE '%album_issue'",
                                (first,)).fetchall()
        assert [r[0] for r in actions] == ["edit_album_issue", "close_album_issue"]


def test_revision_keeps_ids_and_checks_changed_preview(env, parsed):
    api, engine, _ = env
    doc = parsed.model_copy(deep=True)
    s2 = next(s for s in doc.sheets if s.sheet_no == 2)
    doc.sheets = [s2]
    t = next(t for t in s2.tables if t.kind == "spec_concrete")
    s2.tables = [t]
    t.rows = t.rows[:2]
    for r in t.rows:
        r.verified = True
    first = save_revision(doc, "committed")
    opts = {"concrete_work_id": 1}
    p = api.post(route(first, "preview"), json=opts).json()
    assert api.post(route(first, "apply"), json=dict(opts, token=p["token"])).status_code == 200
    with Session(engine) as db:
        first_id = db.scalar(select(AlbumMaterialItem.id).order_by(AlbumMaterialItem.id))
        old_constructions = db.scalar(select(func.count(AlbumConstruction.id)))
    doc.revision = "01"
    s2.stamp.revision = "01"
    t.rows[0].volume_m3 = Decimal("12.03")
    t.rows.pop()
    second = save_revision(doc, "committed", sha="a" * 64)
    p = api.post(route(second, "preview"), json=opts).json()
    assert p["counts"]["update"] == 2 and p["counts"]["remove"] == 2
    with Session(engine) as db:
        db.get(AlbumMaterialItem, first_id).note = "Правка после предпросмотра"
        db.commit()
    assert api.post(route(second, "apply"), json=dict(opts, token=p["token"])).status_code == 409
    opts["replace_existing"] = True
    p = api.post(route(second, "preview"), json=opts).json()
    assert api.post(route(second, "apply"), json=dict(opts, token=p["token"])).status_code == 200
    with Session(engine) as db:
        item = db.scalar(select(AlbumMaterialItem))
        assert item.id == first_id
        assert item.planned_quantity == 12.03 and item.note == "Правка после предпросмотра"
        assert db.scalar(select(func.count(AlbumMaterialItem.id))) == 1
        assert db.scalar(select(func.count(AlbumConstruction.id))) == old_constructions
        assert db.scalar(select(func.count(AlbumWorkItem.id))) == 1
    assert api.post(route(first, "preview"), json=opts).status_code == 409


def test_duplicate_album_cipher_requires_one_target(env, parsed):
    api, engine, _ = env
    revision = save_revision(parsed, "committed")
    with Session(engine) as db:
        db.add(DrawingAlbum(id=3, site_id=1, code=parsed.cipher_norm))
        db.commit()
    response = api.post(route(revision, "preview"), json={})
    assert response.status_code == 409
    assert api.get("/api/work-places/albums/1/rd-import").json()["revisions"] == []


@pytest.mark.parametrize("excel_first", [True, False])
def test_shared_concrete_reference_regardless_of_upload_order(env, parsed, excel_first):
    api, engine, _ = env
    doc = parsed.model_copy(deep=True)
    for s in doc.sheets:
        for t in s.tables:
            for row in t.rows:
                row.verified = True
    revision = save_revision(doc, "committed")
    with Session(engine) as db:
        db.add(Section(id=1, site_id=1, name="Секция 4"))
        db.get(DrawingAlbum, 1).section_id = 1
        if not excel_first:
            db.delete(db.get(Material, 1))
        db.commit()

    def add_excel_plan():
        with Session(engine) as db:
            db.add(ExcelHistoryBatch(id=1, site_id=1, kind="concrete", filename="Бетон.xlsx", digest="0" * 64,
                                     applied_by_id=1, issues=[]))
            db.add(ExcelHistoryRow(id=1, batch_id=1, album_id=1, stream="concrete_plan", sheet="Свод", row_no=10,
                                   amount=8.68, details={"construct": "Балка", "position": "Бм1.1", "grade": "B30",
                                                         "plan": 8.68, "axis": "", "level": "", "work": "Бетонирование"}))
            bind_rows(db)
            db.commit()

    if excel_first:
        add_excel_plan()
    assert api.get("/api/work-places/albums/1").json()["rebar_positions"] == 0
    opts = {"concrete_work_id": 1, "replace_existing": True}
    preview = api.post(route(revision, "preview"), json=opts).json()
    same = [r for r in preview["rows"] if r["kind"] == "materials" and r["scope"] == "Бм1.1" and r["name"].startswith("Бетон ")]
    assert len(same) == 1
    if excel_first:
        assert same[0]["action"] == "skip" and "Excel" in same[0]["reason"]
    assert api.post(route(revision, "apply"), json=dict(opts, token=preview["token"])).status_code == 200
    album = api.get("/api/work-places/albums/1").json()
    assert album["rebar_positions"] > 0 and album["rebar_planned"] > 0
    if not excel_first:
        add_excel_plan()
    with Session(engine) as db:
        link = db.get(WorkbookCatalogLink, 1)
        material_ids = [m.id for m in db.scalars(select(Material)) if m.name.startswith("Бетон ")]
        assert material_ids == [link.material_id]
        item = db.scalar(select(AlbumMaterialItem).where(
            AlbumMaterialItem.construction_id == link.construction_id, AlbumMaterialItem.material_id == link.material_id))
        assert (item is None) == excel_first
        assert sum(r.volume for r in concrete_view(db)[0]) == pytest.approx(579.17)
