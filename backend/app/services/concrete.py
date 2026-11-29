"""Прогресс бетонирования: «уложено» в своде по бетону.

Свод заказчика (вкладка «Свод», 141 конструкция / 267 работ) задаёт ПЛАН по
конструкциям, а факт укладки приходит из ежедневных отчётов прорабов —
в факте есть альбом РД и секция, но нет привязки к конкретной конструкции.

Правило расчёта (честное и воспроизводимое):
  1. факты с видом работ, у которого признак «Бетонные работы» (is_concrete),
     группируются по связке «альбом РД + секция»;
  2. внутри группы фактический объём распределяется по конструкциям свода
     пропорционально их плановому объёму;
  3. факт без альбома распределяется только внутри указанной секции или зоны;
  4. факты без места и факты, для которых нет подходящих конструкций,
     остаются нераспределёнными.

Пересчёт вызывается после создания/правки/удаления бетонного факта, после
перезагрузки свода из файла и вручную: `POST /api/concrete/recalc`.
"""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ConcreteStructure, DrawingAlbum, WorkFact, WorkType
from .work_location import section_for, zone_branch


def concrete_fact_buckets(db: Session) -> list[tuple[int | None, int | None, int | None, float]]:
    """Фактический объём бетона по связкам «альбом + секция»."""
    rows = db.execute(
        select(WorkFact.album_id, WorkFact.section_id, WorkFact.zone_id, func.coalesce(func.sum(WorkFact.volume), 0.0))
        .join(WorkType, WorkType.id == WorkFact.work_type_id)
        .where(WorkType.is_concrete.is_(True))
        .group_by(WorkFact.album_id, WorkFact.section_id, WorkFact.zone_id)
    ).all()
    return [(a, s, z, float(v or 0)) for a, s, z, v in rows if float(v or 0) > 0]


def allocation_groups(db, structures):
    locations = [(c, section_for(c)) for c in structures]
    zones = {}
    for album_id, section_id, zone_id, volume in concrete_fact_buckets(db):
        if not any((album_id, section_id, zone_id)):
            yield [], volume
            continue
        album = db.get(DrawingAlbum, album_id) if album_id else None
        if album_id and (not album or (section_id and section_id != album.section_id)):
            yield [], volume
            continue
        if zone_id and zone_id not in zones:
            zones[zone_id] = set(zone_branch(db, zone_id))
        yield [c for c, section in locations
               if (album_id is None or c.album_id == album_id)
               and (section_id is None or (section and section.id == section_id))
               and (zone_id is None or (section and section.zone_id in zones[zone_id]))], volume


def unallocated_volume(db, structures):
    return round(sum(v for group, v in allocation_groups(db, structures) if not group), 2)


def recalc_poured(db: Session, *, commit: bool = True) -> dict:
    """Пересчитывает «уложено» по всем конструкциям свода."""
    db.flush()
    structures = list(db.scalars(
        select(ConcreteStructure).where(ConcreteStructure.is_active.is_(True))).all())
    for c in structures:
        c.poured_volume = 0.0

    unallocated = 0.0
    for group, volume in allocation_groups(db, structures):
        if not group:
            unallocated += volume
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
    return {"structures": len(structures), "poured": poured, "volume": plan, "unallocated": round(unallocated, 2),
            "percent": round(poured / plan * 100, 1) if plan else 0.0}
