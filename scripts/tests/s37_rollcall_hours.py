"""Effective timesheet hours follow assigned work until manually overridden."""
from contextlib import closing
from datetime import timedelta
from io import BytesIO
import sys

from openpyxl import load_workbook

from _harness import Suite, run, today


def body(s):
    with closing(s.client("prorab")) as pro, closing(s.client("admin")) as admin:
        workers = pro.get("/api/workers/search", params={"q": "а", "limit": 4}).raise_for_status().json()["items"]
        ids = [w["id"] for w in workers]
        day = (today() - timedelta(days=101)).isoformat()
        report = pro.get("/api/daily-report", params={"on_date": day}).raise_for_status().json()
        path = f"/api/reports/{report['id']}"
        try:
            for worker_id in ids:
                report = pro.post(path + "/rollcall", json={"worker_id": worker_id}).raise_for_status().json()
            s.eq("для явившихся без работ действует норматив", report["totals"]["timesheet_hours"], 40)

            wt = next(w for w in pro.get("/api/refs/work-types").raise_for_status().json()["items"]
                      if not w.get("is_shop") and not w.get("is_rebar"))

            def work(allocations):
                return {"workers": [{"worker_id": wid, "hours": hrs} for wid, hrs in allocations]}

            for allocations in (list(zip(ids, (10, 10, 10, 3))), [(ids[-1], 4)]):
                report = pro.post(path + "/work-items", json={
                    "work_type_id": wt["id"], "volume": 1, **work(allocations),
                }).raise_for_status().json()

            def assert_hours(label, report, matrix, timesheet):
                s.eq(label, [report["totals"][key] for key in ("matrix_hours", "timesheet_hours")],
                     [matrix, timesheet])

            assert_hours("работы и табель совпадают", report, 37, 37)
            s.eq("часы на двух работах складываются по сотруднику",
                 {r["worker_id"]: r["hours"] for r in report["rollcall"]}, dict(zip(ids, (10, 10, 10, 7))))
            expected = "часы исполнителей) — 37.0 ч; табель / по карнету — 37.0 ч"
            html = pro.get(path + "/print").raise_for_status().text
            s.check("часы в печатной форме", expected in html)
            xlsx = pro.get(path + "/shift.xlsx").raise_for_status().content
            with closing(load_workbook(BytesIO(xlsx), read_only=True)) as book:
                s.check("часы в Excel", any(expected in str(cell) for row in book.active.values for cell in row))

            second = report["work_items"][-1]["id"]
            report = pro.patch(f"{path}/work-items/{second}", json={
                "work_type_id": wt["id"], "volume": 1, **work([(ids[-1], 2)]),
            }).raise_for_status().json()
            assert_hours("изменение работы сразу пересчитывает часы", report, 35, 35)
            pro.delete(f"{path}/work-items/{second}").raise_for_status()
            report = pro.get(path).raise_for_status().json()
            assert_hours("удалённая работа не входит в табель", report, 33, 33)

            for manual in (10, 0):
                report = pro.patch(path + "/timesheet", json={"entries": [
                    {"worker_id": ids[-1], "hours": manual},
                ]}).raise_for_status().json()
                assert_hours(f"ручные {manual} ч имеют приоритет", report, 33, 30 + manual)
        finally:
            admin.delete(path).raise_for_status()


if __name__ == "__main__":
    sys.exit(run(Suite("s37_rollcall_hours", "Табель по часам исполнителей"), body))
