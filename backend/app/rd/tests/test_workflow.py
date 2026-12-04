from io import BytesIO
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pymupdf
import pytest

from app.rd.repository import connection
from app.rd.router import router
from app.security import current_user

from test_golden import SAMPLE


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RD_DATA_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=42, effective_role="engineer")
    return TestClient(app, base_url="http://testserver/api/rd"), app


def run_worker():
    subprocess.run([sys.executable, "-m", "app.rd.worker", "--once"], check=True, timeout=60)


def test_review_publication_and_exports(client):
    api, app = client
    # Authentication override represents an authenticated user; role gate still runs.
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=44, effective_role="foreman")
    assert api.get("documents").status_code == 403
    app.dependency_overrides[current_user] = lambda: SimpleNamespace(id=42, effective_role="engineer")
    with SAMPLE.open("rb") as file:
        response = api.post("documents", files={"file": (SAMPLE.name, file)})
    assert response.status_code == 202
    rid = response.json()["revision_id"]
    path = f"revisions/{rid}"
    assert api.get(path).json()["status"] == "queued"
    with SAMPLE.open("rb") as file:
        assert api.post("documents", files={"file": (SAMPLE.name, file)}).json()["revision_id"] == rid
    assert not api.get(f"{path}/sheets").json()
    run_worker()
    assert api.get(path).json()["status"] == "review"
    assert api.post(f"{path}/commit").status_code == 409
    sheets = api.get(f"{path}/sheets").json()
    concrete = next(s for s in sheets if s["sheet_no"] == 2)["id"]
    image = api.get(f"sheets/{concrete}/render")
    assert image.headers["content-type"] == "image/webp" and image.content[:4] == b"RIFF"
    rows = api.get(f"sheets/{concrete}/items").json()["tables"][0]["rows"]
    assert len(rows) == 23 and rows[0]["prov"]["bbox"]
    assert api.patch(f"items/{rows[0]['id']}", json={"note": "=literal", "uncertain": True}).json()["prov"]["source"] == "manual"
    sheet3 = next(s for s in sheets if s["sheet_no"] == 3)["id"]
    tables = api.get(f"sheets/{sheet3}/items").json()["tables"]
    vrs = next(t for t in tables if t["kind"] == "vrs")
    entry = next(r for r in vrs["vrs"] if r["diameter_mm"] == 16 and r["element_mark"] == "Пп1")
    row_url = f"tables/{vrs['id']}/vrs/{entry['id']}"
    payload = {"element_mark": "Пп1", "steel_class": "A500CE", "diameter_mm": 16, "mass_kg": "14.01"}
    assert api.patch(row_url, json=payload).json()["prov"]["source"] == "manual"
    assert any(i["code"] == "E104" for i in api.get("issues", params={"revision_id": rid}).json())
    assert api.patch(row_url, json=dict(payload, mass_kg=entry["mass_kg"])).status_code == 200
    assert not any(i["code"] == "E104" for i in api.get("issues", params={"revision_id": rid}).json())
    details = next(t for t in tables if t["kind"] == "details")
    assert api.post(f"tables/{details['id']}/details", json={
        "pos": "Д123", "variant_idx": 0, "params": {"A": "100"}
    }).json()["prov"]["source"] == "manual"
    assert api.get(f"{path}/export.xlsx", params={"order_only": "true"}).status_code == 409
    for issue in api.get("issues", params={"revision_id": rid, "severity": "error"}).json():
        assert api.post(f"issues/{issue['id']}/resolve", json={"note": "Сверено с чертежом"}).status_code == 200
    assert api.post(f"{path}/commit").status_code == 409
    for s in sheets:
        assert api.post(f"sheets/{s['id']}/accept").status_code == 200
    assert api.post(f"{path}/commit").json()["status"] == "committed"
    assert api.patch(f"items/{rows[0]['id']}", json={"qty": "1"}).status_code == 409
    export = api.get(f"{path}/export.xlsx")
    book = load_workbook(BytesIO(export.content))
    assert book.sheetnames == ["Паспорт", "Бетон", "Арматура", "Муфты", "Закладные", "ВРС", "Детали", "Проблемы"]
    assert book["Бетон"]["V2"].value == "=literal" and book["Бетон"]["V2"].data_type == "s"
    order = load_workbook(BytesIO(api.get(f"{path}/export.xlsx", params={"order_only": "true"}).content))
    assert order["Бетон"].max_row == book["Бетон"].max_row - 1
    assert not any(row[5] == "АБ-1" for row in order["Закладные"].values)
    with connection() as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("SELECT actor_id FROM rd_published_revision").fetchone()[0] == 42
        change = db.execute("SELECT * FROM rd_audit WHERE action='edit_item'").fetchone()
        assert change["actor_id"] == 42 and "literal" in change["after_json"] and "literal" not in change["before_json"]


def test_chunk_upload_and_revision_diff(client, tmp_path):
    api, _ = client
    # Keep real geometry; replace one stamp revision on a one-sheet sample subset.
    part = tmp_path / "part.pdf"
    revised = tmp_path / "revised.pdf"
    with pymupdf.open(SAMPLE) as original, pymupdf.open() as pdf:
        pdf.insert_pdf(original, from_page=2, to_page=2)
        pdf.save(part)
        page = pdf[0]
        old = page.search_for("РЕВИЗИЯ 00")[0]
        page.add_redact_annot(old, fill=(1, 1, 1))
        page.apply_redactions(images=0, graphics=0)
        font = Path(__file__).resolve().parents[2] / "static/fonts/DejaVuSans.ttf"
        page.insert_text((old.x0, old.y1 - 2), "РЕВИЗИЯ 01", fontname="cyr", fontfile=str(font), fontsize=9)
        pdf.save(revised)
    first = api.post("documents", files={"file": ("part.pdf", part.read_bytes())}).json()
    buf = revised.read_bytes()
    token = api.post("uploads", json={"filename": "revised.pdf", "size": len(buf)}).json()["upload_id"]
    def send(offset, contents):
        return api.put(f"uploads/{token}", params={"offset": offset}, files={"file": ("chunk.pdf", contents)})
    mid = len(buf) // 2
    assert send(mid, buf[mid:]).status_code == 409
    assert send(0, buf[:mid]).json() == {"received": mid}
    assert send(0, buf[:mid]).json() == {"received": mid}
    second = send(mid, buf[mid:]).json()
    assert second["revision_id"] != first["revision_id"]
    assert send(mid, buf[mid:]).json()["revision_id"] == second["revision_id"]
    run_worker()
    run_worker()
    base = first["revision_id"]
    rev = second["revision_id"]
    assert api.get(f"revisions/{rev}").json()["revision"] == "01"
    diff = f"revisions/{rev}/diff"
    assert api.get(diff, params={"base_id": base}).json() == []
    page_id = api.get(f"revisions/{rev}/sheets").json()[0]["id"]
    item = api.get(f"sheets/{page_id}/items").json()["tables"][0]["rows"][0]
    assert api.patch(f"items/{item['id']}", json={"volume_m3": "9.05"}).status_code == 200
    result = api.get(diff, params={"base_id": base}).json()
    assert len(result) == 1 and result[0]["after"][0]["volume_m3"] == "9.05"
