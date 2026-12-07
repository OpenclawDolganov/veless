"""Per-album progress columns bound to defined plan and accounting measures."""
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select

from ..models import AlbumProgressLayout, Unit, WorkFact, WorkType

COLUMN_LABELS = {
    "name": "Показатель",
    "plan": "Проект по РД",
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
    return saved.columns if saved else column_catalog()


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
