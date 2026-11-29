"""Shared lookup for older writers that submit the category by name."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import WorkTypeCategory


def ensure_work_type_category(db: Session, name: str) -> WorkTypeCategory:
    category = db.scalar(select(WorkTypeCategory).where(WorkTypeCategory.name == name))
    if category is None:
        category = WorkTypeCategory(name=name)
        db.add(category)
        db.flush()
    return category
