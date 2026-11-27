#!/usr/bin/env python3
"""Генерация docs/diagrams/er.dot из фактической схемы SQLite-БД.

Запуск из корня репозитория:
    backend/.venv/bin/python scripts/gen_er.py [путь-к-бд]
По умолчанию — backend/data/veles.db (после `alembic upgrade head`/сидов).
Далее: dot -Tsvg docs/diagrams/er.dot -o docs/diagrams/er.svg (и -Tpng).
"""
import os
import sqlite3
import sys

DB = sys.argv[1] if len(sys.argv) > 1 else os.path.join('backend', 'data', 'veles.db')
OUT = os.path.join('docs', 'diagrams', 'er.dot')

KEY_COLS = ('id', 'report_date', 'shift', 'status', 'full_name', 'username',
            'role', 'volume', 'hours', 'present', 'data_hash', 'action', 'created_at')

CLUSTERS = [
    ('org', 'Организации и персонал', ['organizations', 'positions', 'specialities', 'workers', 'users']),
    ('struct', 'Структура объекта', ['sites', 'projects', 'contracts', 'zones', 'sections', 'drawing_albums', 'concrete_structures']),
    ('refs', 'Нормативные справочники', ['units', 'work_types', 'material_types', 'materials', 'machinery_types', 'machinery', 'rebar_positions']),
    ('prod', 'Планы и факты выполнения', ['work_plans', 'work_facts', 'fact_workers', 'fact_machinery', 'fact_materials', 'fact_rebar_items', 'shop_records']),
    ('daily', 'Ежедневный отчёт прораба', ['shift_reports', 'shift_rollcall', 'shift_work_items', 'shift_work_rebar_items', 'shift_work_workers', 'shift_material_items', 'shift_machinery_items', 'photos_archive']),
    ('sign', 'Подписи, аудит, уведомления', ['signature_certificates', 'signature_history', 'audit_log', 'notifications', 'background_tasks']),
    ('rc', 'Центр отчётов', ['report_templates', 'report_schedules', 'report_deliveries']),
    ('tg', 'Telegram-бот', ['telegram_links', 'telegram_link_codes']),
]
COLORS = {'org': '#e8f1fb', 'struct': '#eaf7ee', 'refs': '#fdf6e3', 'prod': '#f3eafb',
          'daily': '#fdeaea', 'sign': '#eef2f7', 'rc': '#e8fbf6', 'tg': '#e8f8fd'}


def main() -> None:
    db = sqlite3.connect(DB)
    tables = [r[0] for r in db.execute(
        "select name from sqlite_master where type='table' "
        "and name not like 'sqlite_%' and name != 'alembic_version' order by name")]
    cols = {}
    for t in tables:
        names = [c[1] for c in db.execute(f'pragma table_info("{t}")')]
        cols[t] = [n for n in names if n in KEY_COLS][:6]
    edges = {}
    for t in tables:
        for fk in db.execute(f'pragma foreign_key_list("{t}")'):
            edges.setdefault((t, fk[2]), []).append(fk[3])

    out = ['// ER-диаграмма «ВелесстройМонтаж» (сгенерировано из схемы БД: '
           f'{len(tables)} таблиц, {sum(len(v) for v in edges.values())} FK)',
           'digraph ER {',
           '  graph [rankdir=LR, fontname="DejaVu Sans", labelloc=t, fontsize=20, '
           f'label="ВелесстройМонтаж · ER-диаграмма ({len(tables)} таблицы, '
           f'{sum(len(v) for v in edges.values())} FK)"];',
           '  node [shape=record, fontname="DejaVu Sans", fontsize=10, style=filled];',
           '  edge [fontname="DejaVu Sans", fontsize=8, color="#5b6b82", arrowsize=.7];']
    for cid, title, members in CLUSTERS:
        out.append(f'  subgraph cluster_{cid} {{ label="{title}"; style=rounded; '
                   f'color="#c3ccd8"; bgcolor="{COLORS[cid]}";')
        for t in members:
            if t not in tables:
                continue
            fields = cols.get(t, [])
            label = '{' + t + ('|' + '|'.join(f'<{c}> {c}' for c in fields) if fields else '') + '}'
            out.append(f'    {t} [label="{label}", fillcolor=white];')
        out.append('  }')
    for (src, col), v in sorted(edges.items()):
        tgt = v[0]
        if src not in tables or tgt not in tables:
            continue
        lab = col.replace('_id', '').replace('_', ' ')
        out.append(f'  {src}:{src} -> {tgt} [label=" {lab}  ", arrowhead=crow];')
    out.append('}')
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')
    print(f'{OUT}: {len(tables)} таблиц, {sum(len(v) for v in edges.values())} FK')


if __name__ == '__main__':
    main()
