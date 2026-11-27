#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Очистка демо-данных из БД VelesStroy.

Удаляет демо-контент и операционные данные:
  • альбомы РД            (drawing_albums + album_work_items/ВОР)
  • арматура              (rebar_positions)
  • цех                   (shop_records)  — привязан к позициям арматуры
  • бетон                 (concrete_structures)
  • выполняемые работы    (work_facts, work_plans, shift_reports и все их дети)

СОХРАНЯЕТ: структуру (sites/projects/contracts/zones/sections), пользователей,
справочники (units/material_types/materials/machinery_types/machinery/work_types),
рабочих (workers), positions/specialities/organizations.

Безопасность:
  • по умолчанию DRY-RUN (ничего не меняет, только показывает счётчики);
  • --apply  → сначала создаёт бэкап БД, затем удаляет в одной транзакции;
  • порядок удаления — от дочерних таблиц к родительским (без висячих FK);
  • photos_archive не удаляется, но его ссылки на факты/отчёты зануляются.

Запуск (на сервере, от пользователя, владеющего БД — обычно veles):
  sudo systemctl stop veles
  sudo -u veles /opt/veles/backend/.venv/bin/python \
       /opt/veles/scripts/cleanup_demo_data.py --dry-run     # сначала посмотреть
  sudo -u veles /opt/veles/backend/.venv/bin/python \
       /opt/veles/scripts/cleanup_demo_data.py --apply       # затем применить
  sudo systemctl start veles

Можно указать путь к БД явно:  ... cleanup_demo_data.py --db /path/to/veles.db --apply
"""
import argparse
import os
import shutil
import sqlite3
import sys
import time

# Порядок удаления: дочерние таблицы раньше родительских.
DELETE_ORDER = [
    # --- операционные: факты и их дети ---
    "fact_machinery",
    "fact_workers",
    "fact_materials",
    "fact_rebar_items",
    # --- операционные: сменные отчёты и их дети ---
    "shift_work_rebar_items",
    "shift_work_workers",
    "shift_rollcall",
    "shift_material_items",
    "shift_machinery_items",
    "shift_work_items",
    "work_facts",
    "shift_reports",
    "work_plans",
    # --- демо-контент: цех (зависит от арматуры) ---
    "shop_records",
    # --- демо-контент: ВОР, бетон, арматура, альбомы ---
    "album_work_items",
    "concrete_structures",
    "rebar_positions",
    "drawing_albums",
]

# Таблицы, которые НЕ удаляются, но могут ссылаться на удаляемые — зануляем ссылки.
# photos_archive -> work_facts(fact_id), shift_reports(report_id)
NULL_REFS = [
    ("photos_archive", ["fact_id", "report_id"]),
]

KEEP_TABLES = [
    "sites", "projects", "contracts", "zones", "sections",
    "users", "workers", "positions", "specialities", "organizations",
    "units", "material_types", "materials",
    "machinery_types", "machinery", "work_types",
]


def table_exists(cur, name: str) -> bool:
    cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,))
    return cur.fetchone() is not None


def columns(cur, name: str):
    cur.execute(f"PRAGMA table_info({name})")
    return {r[1] for r in cur.fetchall()}


def count(cur, name: str) -> int:
    cur.execute(f"SELECT COUNT(*) FROM {name}")
    return cur.fetchone()[0]


def main() -> int:
    ap = argparse.ArgumentParser(description="Очистка демо-данных VelesStroy")
    default_db = os.environ.get(
        "VELES_DB", "/opt/veles/backend/data/veles.db"
    )
    ap.add_argument("--db", default=default_db, help="Путь к файлу БД SQLite")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True,
                      help="Показать, что будет удалено (по умолчанию)")
    mode.add_argument("--apply", action="store_true",
                      help="Реально удалить (с бэкапом)")
    ap.add_argument("--no-vacuum", action="store_true",
                    help="Не выполнять VACUUM после удаления")
    args = ap.parse_args()

    if args.apply:
        dry = False
    else:
        dry = True

    if not os.path.exists(args.db):
        print(f"ОШИБКА: файл БД не найден: {args.db}", file=sys.stderr)
        return 2

    print("=" * 64)
    print("  Очистка демо-данных VelesStroy")
    print(f"  БД:    {args.db}")
    print(f"  Режим: {'DRY-RUN (ничего не меняем)' if dry else 'APPLY (реальное удаление)'}")
    print("=" * 64)

    con = sqlite3.connect(args.db)
    con.execute("PRAGMA foreign_keys=OFF")  # порядок и так безопасный, но страховка
    cur = con.cursor()

    # ---- собираем счётчики "до" ----
    present = [t for t in DELETE_ORDER if table_exists(cur, t)]
    missing = [t for t in DELETE_ORDER if not table_exists(cur, t)]
    before = {t: count(cur, t) for t in present}
    total_before = sum(before.values())

    print("\nУдаляемые таблицы (было строк):")
    for t in present:
        print(f"  {t:24} {before[t]}")
    if missing:
        print("  (отсутствуют в схеме, пропускаем): " + ", ".join(missing))
    print(f"  {'ИТОГО':24} {total_before}")

    print("\nСохраняемые таблицы (останется строк):")
    for t in KEEP_TABLES:
        if table_exists(cur, t):
            print(f"  {t:24} {count(cur, t)}")

    if dry:
        print("\n[DRY-RUN] Изменений не внесено. Для удаления запустите с --apply.")
        con.close()
        return 0

    if total_before == 0:
        print("\nНечего удалять — БД уже чиста. Выход без изменений.")
        con.close()
        return 0

    # ---- бэкап ----
    ts = time.strftime("%Y%m%d-%H%M%S")
    backup = f"{args.db}.bak-{ts}"
    print(f"\nСоздаю бэкап: {backup}")
    # корректный бэкап даже при открытом соединении — через backup API
    dst = sqlite3.connect(backup)
    con.backup(dst)
    dst.close()
    print("  бэкап готов.")

    # ---- удаление в одной транзакции ----
    try:
        cur.execute("BEGIN")
        deleted = {}
        for t in present:
            cur.execute(f"DELETE FROM {t}")
            deleted[t] = cur.rowcount if cur.rowcount is not None else before[t]
        # зануляем ссылки в сохраняемых таблицах
        for t, cols in NULL_REFS:
            if not table_exists(cur, t):
                continue
            have = columns(cur, t)
            target = [c for c in cols if c in have]
            if target:
                sets = ", ".join(f"{c}=NULL" for c in target)
                where = " OR ".join(f"{c} IS NOT NULL" for c in target)
                cur.execute(f"UPDATE {t} SET {sets} WHERE {where}")
        con.commit()
    except Exception as e:  # noqa: BLE001
        con.rollback()
        print(f"\nОШИБКА при удалении, изменения откатаны: {e}", file=sys.stderr)
        con.close()
        return 1

    print("\nУдалено строк:")
    for t in present:
        print(f"  {t:24} {deleted.get(t, 0)}")

    # ---- контроль "после" ----
    after = {t: count(cur, t) for t in present}
    leftover = {t: n for t, n in after.items() if n != 0}
    if leftover:
        print("\nВНИМАНИЕ: после удаления остались строки:", leftover, file=sys.stderr)
    else:
        print("\nКонтроль: все удаляемые таблицы пусты. OK.")

    if not args.no_vacuum:
        print("Выполняю VACUUM (освобождаю место)...")
        con.isolation_level = None
        cur.execute("VACUUM")

    con.close()

    size = os.path.getsize(args.db) / (1024 * 1024)
    print(f"\nГотово. Размер БД: {size:.2f} МБ. Бэкап: {backup}")
    print("Теперь запустите сервис:  sudo systemctl start veles")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
