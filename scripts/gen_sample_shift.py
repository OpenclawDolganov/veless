#!/usr/bin/env python3
"""Примеры эталонных выгрузок из демо-данных → docs/examples/*.xlsx.

Берёт самый «насыщенный» отправленный отчёт прораба за последние 14 дней
и сохраняет четыре выгрузки: эталонную форму «Отчёт за смену», полный отчёт,
машино-часы и табель. Требуется запущенный бэкенд (по умолчанию http://127.0.0.1:8000)
с DEMO_DATA=1.

    python3 scripts/gen_sample_shift.py            # сервер на :8000
    BASE=http://10.0.0.5:8000 python3 scripts/gen_sample_shift.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx

BASE = os.environ.get("BASE", "http://127.0.0.1:8000")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "examples"

KINDS = [
    ("shift.xlsx", "otchet_za_smenu_PRIMER.xlsx", "Эталонная форма «Отчёт за смену» (шаблон заказчика)"),
    ("full.xlsx", "otchet_polnyy_PRIMER.xlsx", "Полный отчёт: работы, материалы, арматура, техника, табель"),
    ("machinery.xlsx", "mashino_chasy_PRIMER.xlsx", "Техника и машино-часы за смену"),
    ("timesheet.xlsx", "tabel_PRIMER.xlsx", "Табель бригады с привязкой часов к работам"),
]


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=BASE, timeout=120) as c:
        login = c.post("/api/auth/login", json={"username": "admin", "password": "demo123"})
        if login.status_code != 200:
            print(f"не удалось войти ({login.status_code}). Запустите бэкенд с DEMO_DATA=1: {BASE}")
            return 1
        token = login.json()["access_token"]
        c.headers["Authorization"] = f"Bearer {token}"

        reports = c.get("/api/reports", params={"limit": 500}).json()["items"]
        candidates = [r for r in reports if r["status"] in ("submitted", "verified")][:60]
        if not candidates:
            print("нет отправленных отчётов — включите DEMO_DATA=1")
            return 1
        best, best_score = None, -1
        for r in candidates:                      # самый насыщенный отчёт: работы+техника+арматура
            d = c.get(f"/api/reports/{r['id']}").json()
            score = (len(d.get("work_items") or []) * 3 + len(d.get("machinery_items") or [])
                     + len(d.get("rollcall") or []) + bool(d.get("material_items")))
            if score > best_score:
                best, best_score = d, score
        rep = best
        totals = rep.get("totals") or {}
        print(f"отчёт #{rep['id']} · {rep['report_date']} · {rep['shift']} · {rep['foreman']} · "
              f"работ: {totals.get('works')} · часов: {totals.get('work_hours')} · арматура: {totals.get('rebar_kg')} кг")

        for kind, name, title in KINDS:
            r = c.get(f"/api/reports/{rep['id']}/{kind}")
            if r.status_code != 200:
                print(f"  ✗ {kind}: {r.status_code}")
                return 1
            (OUT / name).write_bytes(r.content)
            print(f"  ✓ docs/examples/{name} ({len(r.content) // 1024} КБ) — {title}")

        # печатная форма A4 (HTML) — для примера вёрстки печати
        r = c.get(f"/api/reports/{rep['id']}/print")
        if r.status_code == 200:
            (OUT / "pechat_A4_PRIMER.html").write_bytes(r.content)
            print("  ✓ docs/examples/pechat_A4_PRIMER.html — печатная форма A4")
    return 0


if __name__ == "__main__":
    sys.exit(main())
