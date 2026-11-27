"""Прогресс бетонирования: «уложено» в своде по бетону.

Свод заказчика (вкладка «Свод», 141 конструкция / 267 работ) задаёт ПЛАН по
конструкциям, а факт укладки приходит из ежедневных отчётов прорабов —
в факте есть альбом РД и секция, но нет привязки к конкретной конструкции.

Правило расчёта (честное и воспроизводимое):
  1. факты с видом работ, у которого признак «Бетонные работы» (is_concrete),
     группируются по связке «альбом РД + секция»;
  2. внутри группы фактический объём распределяется по конструкциям свода
     пропорционально их плановому объёму;
  3. если у факта не указан альбом — группа определяется секцией, если не
     указано и это — объём распределяется по всему своду;
  4. итоги по альбому и по секции при этом сходятся с фактами дословно
     (проверка в тестах), а процент по конструкции остаётся осмысленным.

Пересчёт вызывается после создания/правки/удаления бетонного факта, после
перезагрузки свода из файла и вручную: `POST /api/concrete/recalc`.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ConcreteStructure, WorkFact, WorkType


def concrete_fact_buckets(db: Session) -> list[tuple[int | None, int | None, float]]:
    """Фактический объём бетона по связкам «альбом + секция»."""
    rows = db.execute(
        select(WorkFact.album_id, WorkFact.section_id, func.coalesce(func.sum(WorkFact.volume), 0.0))
        .join(WorkType, WorkType.id == WorkFact.work_type_id)
        .where(WorkType.is_concrete.is_(True))
        .group_by(WorkFact.album_id, WorkFact.section_id)
    ).all()
    return [(a, s, float(v or 0)) for a, s, v in rows if float(v or 0) > 0]


def recalc_poured(db: Session, *, commit: bool = True) -> dict:
    """Пересчитывает «уложено» по всем конструкциям свода."""
    structures = list(db.scalars(
        select(ConcreteStructure).where(ConcreteStructure.is_active.is_(True))).all())
    for c in structures:
        c.poured_volume = 0.0

    for album_id, section_id, volume in concrete_fact_buckets(db):
        group = [c for c in structures
                 if (album_id is None or c.album_id == album_id)
                 and (section_id is None or c.section_id == section_id)]
        if not group:
            group = structures
        if not group:
            continue
        plan_total = sum(float(c.volume or 0) for c in group)
        if plan_total <= 0:
            share = volume / len(group)
            for c in group:
                c.poured_volume = round(float(c.poured_volume or 0) + share, 3)
        else:
            for c in group:
                c.poured_volume = round(float(c.poured_volume or 0)
                                        + volume * float(c.volume or 0) / plan_total, 3)

    poured = round(sum(float(c.poured_volume or 0) for c in structures), 2)
    plan = round(sum(float(c.volume or 0) for c in structures), 2)
    if commit:
        db.commit()
    else:
        db.flush()
    return {"structures": len(structures), "poured": poured, "volume": plan,
            "percent": round(poured / plan * 100, 1) if plan else 0.0}
