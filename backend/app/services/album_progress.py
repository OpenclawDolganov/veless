"""Per-album progress columns bound to defined plan and accounting measures."""
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from ..models import AlbumProgressLayout, Unit, WorkFact, WorkType

COLUMN_LABELS = {
    "name": "Показатель",
    "plan": "Объём работ по РД",
    "excel": "История Excel",
    "overlap": "Пересечение с вебом",
    "web": "Веб-учёт",
    "total": "Выполнено всего",
    "unplanned": "Из Excel без проекта",
    "balance": "Остаток",
}
ColumnSource = Literal["name", "plan", "excel", "overlap", "web", "total", "unplanned", "balance"]


class ProgressColumn(BaseModel):
    source: ColumnSource
    title: str = Field(min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value):
        if not value.strip():
            raise ValueError("Введите название столбца")
        return value.strip()


class ProgressLayout(BaseModel):
    columns: list[ProgressColumn] = Field(min_length=1, max_length=len(COLUMN_LABELS))

    @field_validator("columns")
    @classmethod
    def validate_columns(cls, columns):
        sources = [column.source for column in columns]
        if "name" not in sources or len(sources) != len(set(sources)):
            raise ValueError("Укажите столбец «Показатель»; источники не должны повторяться")
        return columns


def column_catalog():
    return [{"source": source, "title": title} for source, title in COLUMN_LABELS.items()]


def layout(db, aid):
    saved = db.get(AlbumProgressLayout, aid)
    if saved is None:
        return column_catalog()
    # Older layouts also stored the former default title when only the order changed.
    return [{**column, "title": COLUMN_LABELS["plan"]}
            if column["source"] == "plan" and column["title"] == "Проект по РД" else column
            for column in saved.columns]


def display_unit(unit):
    return "м³" if unit == "м3" else unit


def work_rows(db, aid, works):
    """Use album plans and web facts, without attributing workbook totals to new works."""
    rows = {}
    editable_ids = defaultdict(list)
    excel_plans = set()
    for row in works:
        if row.get("work_type_id") is None or row.get("planned_volume") is None or not row.get("is_active"):
            continue
        unit = display_unit(row["unit"])
        key = row["work_type_id"], unit
        group = rows.setdefault(key, {"name": row["work_type"], "unit": unit, "plan": 0})
        group["plan"] += row["planned_volume"]
        if row.get("read_only"):
            excel_plans.add(key)
        else:
            editable_ids[key].append(row["id"])

    web = defaultdict(float)
    q = (select(WorkType.id, WorkType.name, Unit.name, func.sum(WorkFact.volume))
         .join(WorkFact, WorkFact.work_type_id == WorkType.id)
         .outerjoin(Unit, WorkType.unit_id == Unit.id)
         .where(WorkFact.album_id == aid).group_by(WorkType.id, WorkType.name, Unit.name))
    for wid, name, unit, volume in db.execute(q):
        unit = display_unit(unit)
        key = wid, unit
        rows.setdefault(key, {"name": name, "unit": unit, "plan": None})
        web[key] = volume

    return [
        {"id": f"work:{wid}:{unit}", "name": row["name"], "unit": row["unit"],
         "plan": round(row["plan"], 3) if row["plan"] is not None else None,
         "web": round(web[wid, unit], 3), "total": round(web[wid, unit], 3),
         "balance": round(row["plan"] - web[wid, unit], 3) if row["plan"] is not None else None,
         "web_only": True, "editable_item_ids": editable_ids[wid, unit],
         "has_excel_plan": (wid, unit) in excel_plans}
        for (wid, unit), row in sorted(rows.items(), key=lambda item: (
            item[1]["name"] or "", item[0][0], item[0][1] or ""))
    ]


def pdf_progress(db, album, plans, pdf_ids):
    """Attribute facts only to a published construction, work type and unit."""
    from .album_pdf_plan import intersects, scope_key
    from .album_specialty_plan import plan_rows
    from .excel_history import history_entries
    from .catalog_identity import steel_class
    from ..models import AlbumMaterialItem

    rows = {}
    groups = {}
    unlinked = {}
    for item in plans:
        if item['id'] not in pdf_ids or not item['is_active']:
            continue
        key = item['work_type_id'], item['construction_id'], display_unit(item['unit'])
        wid, cid, unit = key
        summary = groups.setdefault((wid, unit), {'id': f'work:{wid}:{unit}', 'name': item['work_type'],
            'unit': unit, 'plan': 0, 'web': 0, 'excel': 0, 'overlap': 0, 'web_only': True,
            'editable_item_ids': [], 'scopes': {}})
        summary['plan'] += item['planned_volume']
        summary['editable_item_ids'].append(item['id'])
        summary['scopes'][cid] = (item['construction'] or {}).get('designation')
        rows[key] = summary

    def record(wid, cid, unit, name, scope, amount, source):
        key = wid, cid, display_unit(unit)
        if key in rows:
            rows[key][source] += amount
        elif source != 'overlap':
            row = unlinked.setdefault((key, name), {'id': f'unlinked:{wid}:{cid}:{unit}:{name}',
                'name': name, 'scope': scope, 'unit': key[2], 'web': 0, 'excel': 0})
            row[source] += amount

    for fact in db.scalars(select(WorkFact).where(WorkFact.album_id == album.id, WorkFact.site_id == album.site_id)):
        work = fact.work_type
        record(work.id, fact.construction_id, work.unit.name if work.unit else None, work.name,
               fact.construction.designation if fact.construction else None, fact.volume, 'web')

    overlaps = []
    specialty = {family: list(plan_rows(db, family, album_ids=[album.id])) for family in ('concrete', 'rebar')}
    for _, entry, _, overlap, _ in history_entries(db, album.site_id, [album]):
        family = entry.stream.split('_')[0]
        link = entry.catalog
        if entry.stream.endswith('_plan'):
            if entry.details.get('plan') is None:
                continue
            matches = []
            for _, plan, ref, quantity in specialty[family]:
                material = isinstance(plan, AlbumMaterialItem)
                kind = ref.material_type if material else None
                scope = plan.construction.designation if plan.construction else None
                if intersects(entry.details, family, scope_key(scope), material=ref.name if material else None,
                              steel=(steel_class(kind.grade), kind.diameter) if kind and kind.is_rebar else None,
                              material_id=ref.id if material else None, excel_material_id=link.material_id if link else None):
                    matches.append({'id': f'{plan.__tablename__}:{plan.id}', 'name': ref.name,
                                    'scope': scope, 'quantity': round(quantity, 3)})
            if matches:
                overlaps.append({'id': entry.id, 'sheet': entry.sheet, 'row_no': entry.row_no,
                                 'family': family, 'amount': entry.amount, 'pdf': matches})
            continue
        if not entry.record_date:
            continue
        # Workbook corrections maintain the catalog link. Use the declared unit
        # of the workbook; equal IDs alone cannot reconcile kilograms and tons.
        name = (entry.details.get('work') if family == 'concrete' else
                'Изготовление арматурных деталей' if entry.stream == 'rebar_shop' else 'Монтаж арматуры')
        scope = entry.details.get('position' if family == 'concrete' else 'element')
        record(link.work_type_id if link else None, link.construction_id if link else None,
               'м3' if family == 'concrete' else 'кг', name or 'История Excel', scope, entry.amount,
               'overlap' if overlap else 'excel')

    for row in groups.values():
        scopes = row.pop('scopes')
        row['scope'] = next(iter(scopes.values())) if len(scopes) == 1 else f'{len(scopes)} поз.'
        row['plan'] = round(row['plan'], 3)
    for row in [*groups.values(), *unlinked.values()]:
        row['total'] = round(row['web'] + row['excel'], 3)
        for column in ('web', 'excel', 'overlap'):
            if column in row:
                row[column] = round(row[column], 3)
        if 'plan' in row:
            row['balance'] = round(row['plan'] - row['total'], 3)
    return {'work_rows': sorted(groups.values(), key=lambda r: (r['name'], r['scope'] or '', r['id'])),
            'unlinked_rows': sorted(unlinked.values(), key=lambda r: (r['name'], r['scope'] or '', r['id'])),
            'excel_overlaps': overlaps}
