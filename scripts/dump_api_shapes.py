"""Дамп формы ответов API — для разработки фронтенда (только GET, ничего не меняет).

Запуск: cd backend && .venv/bin/python ../scripts/dump_api_shapes.py [filter]
"""
import json
import os
import sys

os.environ.setdefault("DATABASE_URL", "sqlite:///./data/veles.db")
os.environ.setdefault("DEMO_DATA", "0")
os.environ.setdefault("STORAGE_PATH", "./data/storage")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/../backend')
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

ROUTES = [
    ("/api/health", {}), ("/api/meta", {}), ("/api/sites", {}), ("/api/sites/1", {}),
    ("/api/projects", {}), ("/api/sections", {}), ("/api/zones", {}), ("/api/contracts", {}),
    ("/api/work-places", {}), ("/api/work-places/albums", {}),
    ("/api/refs/catalog", {}), ("/api/refs/work-types", {"limit": 3}),
    ("/api/refs/machinery", {"limit": 2}), ("/api/refs/materials", {"limit": 2}),
    ("/api/refs/units", {"limit": 2}), ("/api/refs/specialities", {"limit": 2}),
    ("/api/refs/positions", {"limit": 2}), ("/api/refs/organizations", {"limit": 2}),
    ("/api/refs/material-types", {"limit": 2}), ("/api/refs/machinery-types", {"limit": 2}),
    ("/api/workers/search", {"q": "Иван", "limit": 2}),
    ("/api/facts", {"limit": 2, "date_from": "2020-01-01"}),
    ("/api/facts/today", {}),
    ("/api/reports", {"limit": 2}), ("/api/daily-report", {}), ("/api/daily-report/history", {"days": 3}),
    ("/api/dashboard", {}), ("/api/dashboard/progress", {}), ("/api/dashboard/reporting", {}),
    ("/api/dashboard/overdue", {}), ("/api/phase2", {}),
    ("/api/headcount", {}), ("/api/headcount/summary", {"days": 3}),
    ("/api/concrete", {"limit": 2}), ("/api/concrete/summary", {}),
    ("/api/rebar/kpi", {}), ("/api/rebar/facets", {}), ("/api/rebar/albums", {}),
    ("/api/rebar/materials", {}), ("/api/rebar/positions", {"limit": 2}),
    ("/api/rebar/shop/kpi", {}), ("/api/rebar/shop/records", {"limit": 2}),
    ("/api/rebar/shop/my-day", {}), ("/api/rebar/shop/progress", {}),
    ("/api/rebar/shop/dynamics", {}), ("/api/rebar/shop/positions-search", {"q": "12"}),
    ("/api/rebar/stock/kpi", {}), ("/api/rebar/stock/facets", {}),
    ("/api/rebar/stock/detail", {}), ("/api/rebar/stock/cuts/section", {}),
    ("/api/reports-center/list", {}), ("/api/reports-center/columns", {}),
    ("/api/reports-center/templates", {}), ("/api/reports-center/schedules", {}),
    ("/api/reports-center/deliveries", {}),
    ("/api/imports/resources", {}),
    ("/api/users", {}), ("/api/audit", {"limit": 2}), ("/api/plans", {}),
    ("/api/photos", {}),
]


def shape(v, depth=0):
    if isinstance(v, dict):
        if depth > 2:
            return "{…}"
        return {k: shape(x, depth + 1) for k, x in list(v.items())[:60]}
    if isinstance(v, list):
        if not v:
            return []
        return [shape(v[0], depth + 1)] + ([f"…+{len(v) - 1}"] if len(v) > 1 else [])
    if isinstance(v, float):
        return round(v, 2)
    if isinstance(v, str) and len(v) > 60:
        return v[:57] + "…"
    return v


def main():
    filt = sys.argv[1] if len(sys.argv) > 1 else ""
    c = TestClient(app)
    who = os.environ.get("DUMP_USER", "admin")
    r = c.post("/api/auth/login", json={"username": who, "password": "demo123"})
    if r.status_code != 200:
        print("login failed", r.status_code, r.text[:200])
        return
    c.headers["Authorization"] = f"Bearer {r.json()['access_token']}"
    for path, params in ROUTES:
        if filt and filt not in path:
            continue
        try:
            resp = c.get(path, params=params)
        except Exception as e:  # noqa: BLE001
            print(f"### {path} EXC {e}")
            continue
        print(f"### {path} {params} -> {resp.status_code}")
        if resp.status_code == 200:
            try:
                print(json.dumps(shape(resp.json()), ensure_ascii=False, indent=1)[:2600])
            except Exception:  # noqa: BLE001
                print("  <binary>")
        else:
            print("  ", resp.text[:200])
        print()


if __name__ == "__main__":
    main()
