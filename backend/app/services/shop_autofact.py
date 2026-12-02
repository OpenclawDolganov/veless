"""Цех как ежедневный отчёт прораба: авто-факт «Изготовление арматурных деталей».

Правила (README, docs/DAILY_REPORT.md):
  * выпуск прораба/мастера цеха за день формирует ОДИН авто-факт цеховой работы
    (client_uid = `shop:{user_id}:{дата}`, исполнитель — «Арматурный цех»,
    статус — «Принята»);
  * авто-факт попадает в ежедневный отчёт прораба, в печать и в Excel;
  * ручное создание/правка такого факта закрыты (400/409) — объём живёт только
    из журнала изготовления;
  * отправленный отчёт замораживает день цеха (409) до возврата офисом.
"""
from __future__ import annotations

from datetime import date as _date

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..load_rebar import SHOP_EXECUTOR, SHOP_WORK_TYPE
from ..models import (
    ShiftReport,
    ShiftWorkItem,
    ShopRecord,
    Site,
    User,
    WorkFact,
    WorkType,
)
from ..security import ADMIN, FOREMAN
from .work_location import place_path


def day_frozen(db: Session, foreman_id: int, day: _date) -> ShiftReport | None:
    """Отправленный/проверенный отчёт прораба за дату → день цеха заморожен."""
    return db.scalar(select(ShiftReport).where(
        ShiftReport.foreman_id == foreman_id,
        ShiftReport.report_date == day,
        ShiftReport.status.in_(("submitted", "verified")),
    ))


def assert_day_editable(db: Session, user: User, foreman_id: int, day: _date) -> None:
    if user.effective_role == ADMIN:
        return
    rep = day_frozen(db, foreman_id, day)
    if rep:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"День {day:%d.%m.%Y} заморожен: отчёт #{rep.id} отправлен. "
            "Правки возможны после возврата отчёта офисом.",
        )


def day_weight(db: Session, foreman_id: int, day: _date) -> tuple[float, int]:
    """Суммарный выпуск (кг) и число записей прораба за день."""
    row = db.execute(
        select(func.coalesce(func.sum(ShopRecord.weight), 0.0), func.count(ShopRecord.id))
        .where(ShopRecord.created_by_id == foreman_id, ShopRecord.record_date == day)
    ).one()
    return round(float(row[0] or 0), 1), int(row[1] or 0)



def is_shop_work(item: ShiftWorkItem) -> bool:
    return bool(item.is_auto and item.work_type and item.work_type.name == SHOP_WORK_TYPE)


def report_shop_records(db: Session, report: ShiftReport) -> list[dict]:
    """Детали того же дневного выпуска, что формирует авто-факт отчёта."""
    if report.shift != "day" or not any(is_shop_work(item) for item in report.work_items):
        return []
    records = db.scalars(select(ShopRecord).where(
        ShopRecord.created_by_id == report.foreman_id,
        ShopRecord.record_date == report.report_date,
    ).order_by(ShopRecord.id)).all()
    result = []
    for record in records:
        album = record.position.album if record.position else None
        result.append({
            "id": record.id, "position_id": record.position_id,
            "album_code": album.code if album else record.album_code,
            "work_place_path": place_path(album.section, album) if album else "",
            "construct": record.construct, "element": record.element,
            "position_no": record.position_no, "diameter": record.diameter,
            "grade": record.grade, "count": record.count, "length": record.length,
            "weight_per_meter": record.weight_per_meter, "weight": record.weight,
            "shift": record.shift,
        })
    return result


def sync_auto_fact(db: Session, foreman_id: int, day: _date, *, commit: bool = True) -> WorkFact | None:
    """Пересоздаёт авто-факт цеховой работы прораба за день (или удаляет при нуле)."""
    wt = db.scalar(select(WorkType).where(WorkType.name == SHOP_WORK_TYPE))
    if not wt:
        return None
    total, count = day_weight(db, foreman_id, day)
    uid = f"shop:{foreman_id}:{day.isoformat()}"
    fact = db.scalar(select(WorkFact).where(WorkFact.client_uid == uid))

    if total <= 0:
        if fact:
            item = db.scalar(select(ShiftWorkItem).where(ShiftWorkItem.fact_id == fact.id))
            if item:
                db.delete(item)
            db.delete(fact)
            if commit:
                db.commit()
        return None

    site = db.scalar(select(Site).order_by(Site.id))
    if fact is None:
        fact = WorkFact(
            site_id=site.id if site else 1, work_type_id=wt.id, foreman_id=foreman_id,
            fact_date=day, shift="day", volume=total, status="accepted",
            is_auto=True, source="auto", client_uid=uid,
            description=f"{SHOP_EXECUTOR}: выпуск за {day:%d.%m.%Y} ({count} записей журнала)",
        )
        db.add(fact)
        db.flush()
    else:
        fact.volume = total
        fact.fact_date = day
        fact.status = "accepted"
        fact.description = f"{SHOP_EXECUTOR}: выпуск за {day:%d.%m.%Y} ({count} записей журнала)"

    # позиция в ежедневном отчёте прораба (если отчёт создан и не заморожен)
    report = db.scalar(select(ShiftReport).where(
        ShiftReport.foreman_id == foreman_id, ShiftReport.report_date == day,
        ShiftReport.shift == "day"))
    if report:
        item = db.scalar(select(ShiftWorkItem).where(ShiftWorkItem.report_id == report.id,
                                                     ShiftWorkItem.work_type_id == wt.id,
                                                     ShiftWorkItem.is_auto.is_(True)))
        if item is None:
            item = ShiftWorkItem(report_id=report.id, work_type_id=wt.id, fact_id=fact.id,
                                 volume=total, status="accepted", is_auto=True,
                                 sort_order=900, description=fact.description)
            db.add(item)
        else:
            item.volume = total
            item.fact_id = fact.id
            item.status = "accepted"
        fact.report_id = report.id
    if commit:
        db.commit()
    return fact


def remove_auto_records_guard(db: Session, record, user: User) -> None:
    """Защита: день отправленного отчёта не редактируется (кроме админа)."""
    if record.created_by_id:
        assert_day_editable(db, user, record.created_by_id, record.record_date)
