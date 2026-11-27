"""Журнал изготовления арматурных изделий (лист «Цех» файла по армированию).

`python -m app.load_shop` — загрузка и сверка с листом «Прогресс цех».
Перезагрузка в работающей системе: `POST /api/rebar/shop/reload` (админ).
"""
from __future__ import annotations

from .load_rebar import load_shop, verify_against_progress  # noqa: F401  (публичный API модуля)


def main() -> None:
    from .database import SessionLocal, init_db

    init_db()
    with SessionLocal() as db:
        stats = load_shop(db)
        print("Журнал цеха:", stats)
        for k, v in (stats.get("verification") or {}).items():
            print(f"   сверка с «Прогресс цех»: {k} = {v}")


if __name__ == "__main__":
    main()
