"""Reference assertions from the issue handoff against the tracked vector PDF."""
from collections import Counter
from decimal import Decimal as D
from pathlib import Path

import pytest

from app.rd.pipeline import parse_document

SAMPLE = Path(__file__).resolve().parents[4] / "2026.11.19 АГА02-03226-001-КЖ-44-РД-РЕВ00.pdf"


@pytest.fixture(scope="module")
def doc():
    return parse_document(SAMPLE)


def sheet(doc, number):
    return next(s for s in doc.sheets if s.sheet_no == number)


def tables(doc, number, kind):
    return [t for t in sheet(doc, number).tables if t.kind == kind]


def spec(doc, number, kind):
    return [r for t in tables(doc, number, kind) for r in t.rows]


def vrs(doc, number, scope="main"):
    return [r for t in tables(doc, number, "vrs" if scope == "main" else "vrs_opening")
            for r in t.vrs if not r.is_subtotal]


def test_concrete_total(doc):
    rows = spec(doc, 2, "spec_concrete")
    volumes = {r.pos: r.volume_m3 for r in rows}
    assert len(rows) == len(volumes) == 23
    assert sum(volumes.values()) == D("579.17")
    assert [volumes[k] for k in ("Пп1", "Пп3", "Бм3.5")] == [D("314.92"), D("81.02"), D("0.08")]
    assert any(i.code == "W109" and i.pos == "Бм3.5" for i in doc.issues)


def test_no_duplicates(doc):
    assert len(spec(doc, 2, "spec_concrete")) == 23
    assert sum(r.mass_kg for r in vrs(doc, 8) if r.element_mark == "Пп1" and r.diameter_mm == 28) == D("476.86")
    assert {2, 8} <= {i.sheet_no for i in doc.issues if i.code == "E001"}


def test_split_number_repair(doc):
    r = next(r for r in spec(doc, 3, "spec_rebar") if r.pos == "П4")
    assert (r.qty, r.mass_total_kg) == (D("13617.21"), D("21487.96"))


def test_row_arithmetic(doc):
    r = next(r for r in spec(doc, 6, "spec_rebar") if (r.pos, r.element_mark) == ("Х3", "Бм5.1"))
    assert (r.qty, r.mass_unit_kg, r.mass_total_kg) == (298, D("3"), D("894"))


def test_spec_vs_vrs_sheet3(doc):
    rows = spec(doc, 3, "spec_rebar")
    assert sum(r.mass_total_kg for r in rows if r.diameter_mm == 16) == D("22530.10")
    assert sum(r.mass_total_kg for r in rows if r.diameter_mm == 25) == D("10162.03")
    assert not any(i.code == "E104" and i.sheet_no == 3 for i in doc.issues)


def test_assembly(doc):
    k = next(r for r in spec(doc, 3, "spec_rebar") if r.pos == "Кр2")
    children = [r for r in spec(doc, 3, "spec_assembly") if r.parent_pos == k.pos]
    assert (k.mass_unit_kg, k.qty, k.mass_total_kg) == (D("11.98"), 123, D("1473.54"))
    assert len(children) == 3 and sum(c.qty * c.mass_unit_kg for c in children) == D("11.979")


def test_cross_sheet_total(doc):
    rows = [r for r in vrs(doc, 6) if r.element_mark == "Бм1.1"]
    columns = sum(r.mass_kg for r in rows)
    assert rows[0].declared_total == D("5864.31")
    assert columns == D("5393.97")
    assert rows[0].declared_total - columns == next(
        r.mass_kg for r in vrs(doc, 7) if r.element_mark == "Бм1.1" and r.diameter_mm == 25)
    assert not any(i.code == "W105" and i.sheet_no == 6 and i.pos == "Бм1.1" for i in doc.issues)


def test_vrs_scope_sheet7(doc):
    def total(diameter, scope):
        return sum(r.mass_kg for r in vrs(doc, 7, scope) if r.diameter_mm == diameter)
    assert total(16, "main") == D("23379.06")
    assert total(25, "main") == D("30273.01")
    assert total(16, "opening") == D("1622.27")
    assert total(20, "opening") == D("644.32")
    assert not any(i.code == "E104" and i.sheet_no == 7 for i in doc.issues)


def test_couplers_keyed_by_diameter(doc):
    counts = Counter()
    for s in doc.sheets:
        for row in spec(doc, s.sheet_no, "spec_coupler"):
            counts[row.pos, row.diameter_mm] += row.qty
    assert counts["Мф2", 25] == 176
    assert counts["Мф2", 28] == 1746


def test_elevation_from_stamp(doc):
    assert sheet(doc, 3).stamp.elevation == D("11.850")
    assert any(i.code == "W101" and i.sheet_no == 3 for i in doc.issues)


def test_uncertainty_flags(doc):
    assert next(r for r in spec(doc, 9, "spec_anchor") if r.pos == "АБ-1").uncertain
    assert any(i.code == "W108" and i.sheet_no == 9 for i in doc.issues)


def test_missing_sheet(doc):
    assert any(i.code == "E110" and i.payload["target_sheet"] == 1 for i in doc.issues)


def test_detail_params(doc):
    row = next(r for t in tables(doc, 3, "details") for r in t.details if r.pos == "Д5")
    assert row.params == {"A": "1185", "B": "265", "C": "1595", "D": "395", "E": "2755", "α": "90.00", "dоп": "200"}


def test_cipher_canon(doc):
    assert doc.cipher_norm == "АГА02-03226-001-КЖ-44-РД"
    assert "АГА02-03226-001-КЖ-40-РД" in sheet(doc, 5).refs
    assert "АГА02-03226-001-КЖ-48-РД" in sheet(doc, 8).refs
    assert any(i.code == "W112" for i in doc.issues)
    assert not any(i.code == "E114" for i in doc.issues)
