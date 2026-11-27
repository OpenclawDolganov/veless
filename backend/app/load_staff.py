"""Загрузка штатной базы персонала из imports/staff_workers.xlsx.

Колонки: ФИО, Фактическая должность, Организация.
Должности и организации, отсутствующие в справочниках, создаются автоматически.
Запуск: `python -m app.load_staff` (идемпотентно).
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .datafiles import IMPORTS_DIR, build_all
from .database import SessionLocal
from .models import Organization, Position, Speciality, Worker

# соответствие «фактическая должность» → рабочая специальность
POSITION_SPECIALITY = {
    "Арматурщик": "Арматурщик",
    "Бетонщик": "Бетонщик",
    "Сварщик": "Сварщик",
    "Монтажник стальных конструкций": "Монтажник стальных конструкций",
    "Каменщик": "Каменщик",
    "Плотник": "Плотник",
    "Столяр": "Столяр",
    "Штукатур": "Штукатур",
    "Маляр": "Маляр",
    "Кровельщик": "Кровельщик",
    "Изолировщик": "Изолировщик",
    "Машинист крана": "Машинист крана",
    "Машинист экскаватора": "Машинист экскаватора",
    "Водитель": "Водитель",
    "Разнорабочий": "Разнорабочий",
}


def _speciality_for(position_name: str) -> str:
    for key, spec in POSITION_SPECIALITY.items():
        if key.lower() in position_name.lower():
            return spec
    return "Разнорабочий"


def ensure_organization(db: Session, name: str, kind: str = "subcontractor") -> Organization:
    org = db.scalar(select(Organization).where(Organization.name == name))
    if not org:
        org = Organization(name=name, kind=kind)
        db.add(org)
        db.flush()
    return org


def ensure_position(db: Session, name: str) -> Position:
    pos = db.scalar(select(Position).where(Position.name == name))
    if not pos:
        pos = Position(name=name, kind="worker")
        db.add(pos)
        db.flush()
    return pos


def ensure_speciality(db: Session, name: str) -> Speciality:
    spec = db.scalar(select(Speciality).where(Speciality.name == name))
    if not spec:
        spec = Speciality(name=name)
        db.add(spec)
        db.flush()
    return spec


def load_staff(db: Session, path: str | Path | None = None, *, create_missing: bool = True) -> dict:
    """Импорт базы сотрудников. Идемпотентно: существующие ФИО обновляются."""
    path = Path(path or Path(settings.imports_dir) / "staff_workers.xlsx")
    if not path.exists():
        if create_missing:
            build_all()
        else:
            raise FileNotFoundError(path)

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    if not rows:
        return {"total": 0, "created": 0, "updated": 0}

    header = [str(c or "").strip().lower() for c in rows[0]]

    def col(*names):
        for n in names:
            for i, h in enumerate(header):
                if h.startswith(n):
                    return i
        return None

    i_fio = col("фио", "ф.и.о")
    i_pos = col("фактическая должность", "должность")
    i_org = col("организация", "подрядчик")
    if i_fio is None:
        raise ValueError("В файле персонала нет колонки «ФИО»")

    org_cache: dict[str, Organization] = {}
    pos_cache: dict[str, Position] = {}
    spec_cache: dict[str, Speciality] = {}
    existing = {w.full_name: w for w in db.scalars(select(Worker)).all()}

    created = updated = skipped = 0
    seen: set[str] = set()
    for r in rows[1:]:
        if not r:
            continue
        fio = str(r[i_fio] or "").strip()
        if not fio or fio.lower() in ("фио",):
            continue
        if fio in seen:      # дубли в файле
            skipped += 1
            continue
        seen.add(fio)
        pos_name = str(r[i_pos] or "").strip() if i_pos is not None else ""
        org_name = str(r[i_org] or "").strip() if i_org is not None else ""

        org = None
        if org_name:
            if org_name not in org_cache:
                kind = "general" if ("велесстроймонтаж" in org_name.lower()) else "subcontractor"
                org_cache[org_name] = ensure_organization(db, org_name, kind)
            org = org_cache[org_name]
        pos = None
        if pos_name:
            if pos_name not in pos_cache:
                pos_cache[pos_name] = ensure_position(db, pos_name)
            pos = pos_cache[pos_name]
        spec = None
        spec_name = _speciality_for(pos_name) if pos_name else None
        if spec_name:
            if spec_name not in spec_cache:
                spec_cache[spec_name] = ensure_speciality(db, spec_name)
            spec = spec_cache[spec_name]

        w = existing.get(fio)
        if w:
            w.position_id = pos.id if pos else w.position_id
            w.speciality_id = spec.id if spec else w.speciality_id
            w.organization_id = org.id if org else w.organization_id
            w.is_active = True
            updated += 1
        else:
            db.add(Worker(
                full_name=fio,
                position_id=pos.id if pos else None,
                speciality_id=spec.id if spec else None,
                organization_id=org.id if org else None,
                source="import",
                is_active=True,
            ))
            created += 1
    db.commit()
    total = db.scalar(select(func.count(Worker.id))) or 0
    return {
        "total": total,
        "created": created,
        "updated": updated,
        "skipped_duplicates": skipped,
        "positions": db.scalar(select(func.count(Position.id))) or 0,
        "specialities": db.scalar(select(func.count(Speciality.id))) or 0,
        "organizations": db.scalar(select(func.count(Organization.id))) or 0,
    }


def main() -> None:
    from .database import init_db

    init_db()
    with SessionLocal() as db:
        stats = load_staff(db)
    print("База персонала загружена:", stats)


if __name__ == "__main__":
    main()
