"""Compare a fresh extraction to stored rows without modifying the revision."""
from collections import Counter
import json

from . import repository as rd


def table_entries(sheet_no, kind, rows, vrs, details):
    for records, keys in (
        (rows, ("group", "element_mark", "parent_pos", "pos", "diameter_mm")),
        (vrs, ("scope", "element_mark", "steel_class", "diameter_mm", "is_subtotal", "subtotal_label")),
        (details, ("pos", "variant_idx")),
    ):
        for row in records:
            identity = [row.get(key) for key in keys]
            mark = row.get("pos") or row.get("element_mark")
            values = {key: value for key, value in row.items()
                      if key not in {"id", "prov", "verified", "steel_class_raw", "sketch_bbox", "has_image"}}
            yield (sheet_no, kind, mark, *identity), values


def report(db, revision_id, doc):
    before, after = {}, {}

    def collect(target, sheet_no, kind, rows, vrs, details):
        for key, values in table_entries(sheet_no, kind, rows, vrs, details):
            target.setdefault(key, Counter())[rd.dumps(values)] += 1

    for sheet in rd.sheets(db, revision_id):
        for table in rd.sheet_tables(db, sheet["id"]):
            collect(before, sheet["sheet_no"], table["kind"], table["rows"], table["vrs"], table["details"])
    for sheet in doc.sheets:
        for table in sheet.tables:
            collect(after, sheet.sheet_no, table.kind,
                    [r.model_dump(mode="json") for r in table.rows],
                    [r.model_dump(mode="json") for r in table.vrs],
                    [r.model_dump(mode="json") for r in table.details])

    changes = []
    for key in sorted(before.keys() | after.keys(), key=str):
        a, b = before.get(key, Counter()), after.get(key, Counter())
        if a != b:
            changes.append({"sheet_no": key[0], "kind": key[1], "mark": key[2],
                            "change": "changed" if a and b else "added" if b else "removed",
                            "before": [json.loads(row) for row in (a - b).elements()],
                            "after": [json.loads(row) for row in (b - a).elements()]})
    return {"changes": changes, "errors": [
        {"code": issue.code, "message": issue.message, "sheet_no": issue.sheet_no, "pos": issue.pos}
        for issue in doc.issues if issue.severity == "error"
    ]}
