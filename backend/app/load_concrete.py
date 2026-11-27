"""Загрузка свода по бетону (вкладка «Свод» файла заказчика).

`python -m app.load_concrete` — идемпотентно: конструкции и объёмы
бетонирования привязываются к альбомам РД по текущему или прежнему шифру.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .datafiles import IMPORTS_DIR, build_all
from .load_rebar import _d, _f, _idx, _read_sheet, _s, _ensure_album, _ensure_section
from .models import ConcreteStructure, DrawingAlbum, WorkType
from .services.rebar import normalize_album_code


def load_concrete(db: Session, path: str | Path | None = None, *, sheet: str = "Свод",
                  create_missing: bool = True) -> dict:
    path = Path(path or Path(settings.imports_dir) / "concrete_svod.xlsx")
    if not path.exists():
        if create_missing:
            build_all()
        else:
            raise FileNotFoundError(path)
    header, rows = _read_sheet(path, sheet)
    c = {
        "album": _idx(header, "Шифр альбома", "Альбом", "Шифр"),
        "section": _idx(header, "Секция", "Место"),
        "name": _idx(header, "Конструкция", "Наименование"),
        "element": _idx(header, "Элемент"),
        "mark": _idx(header, "Марка"),
        "volume": _idx(header, "Объём", "Объем", "V"),
        "works": _idx(header, "Кол-во работ", "Работ", exclude=("объ",)), 
    }
    if c["album"] is None:
        raise ValueError("В листе «Свод» файла бетона нет колонки «Шифр альбома»")

    wt_concrete = db.scalar(select(WorkType).where(WorkType.is_concrete.is_(True)))
    existing: dict[tuple, ConcreteStructure] = {}
    for cs in db.scalars(select(ConcreteStructure)).all():
        existing[(normalize_album_code(cs.album_code), (cs.name or "").strip().lower(),
                  (cs.element or "").strip().lower())] = cs

    created = updated = 0
    total_vol = 0.0
    total_works = 0
    names: set[str] = set()
    albums: set[str] = set()
    for r in rows:
        if not r:
            continue
        raw = _s(r[c["album"]]) if c["album"] is not None and c["album"] < len(r) else None
        code = normalize_album_code(raw)
        if not code:
            continue
        name = _s(r[c["name"]]) if c["name"] is not None and c["name"] < len(r) else None
        element = _s(r[c["element"]]) if c["element"] is not None and c["element"] < len(r) else None
        mark = _s(r[c["mark"]]) if c["mark"] is not None and c["mark"] < len(r) else None
        volume = _f(r[c["volume"]]) if c["volume"] is not None and c["volume"] < len(r) else None
        works = _f(r[c["works"]]) if c["works"] is not None and c["works"] < len(r) else 1
        section_name = _s(r[c["section"]]) if c["section"] is not None and c["section"] < len(r) else None
        if volume is None:
            continue
        album = _ensure_album(db, code, raw, section_name,
                              name=f"Альбом РД {code} (бетон)")
        section = _ensure_section(db, section_name) if section_name else None
        total_vol += volume
        total_works += int(works or 1)
        albums.add(code)
        names.add((name or "").strip().lower())
        key = (code, (name or "").strip().lower(), (element or "").strip().lower())
        cs = existing.get(key)
        if cs:
            cs.volume = volume
            cs.mark = mark or cs.mark
            cs.works_count = int(works or 1)
            cs.album_id = album.id if album else cs.album_id
            cs.album_code = code
            cs.section_id = section.id if section else cs.section_id
            cs.work_type_id = wt_concrete.id if wt_concrete else cs.work_type_id
            cs.is_active = True
            updated += 1
        else:
            cs = ConcreteStructure(
                album_id=album.id if album else None, album_code=code,
                section_id=section.id if section else None, name=name, element=element,
                mark=mark, volume=volume, works_count=int(works or 1),
                work_type_id=wt_concrete.id if wt_concrete else None, source="import",
            )
            db.add(cs)
            existing[key] = cs
            created += 1
    db.commit()
    return {
        "structures": db.scalar(select(func.count(ConcreteStructure.id))) or 0,
        "unique_structures": len(names),
        "works": total_works,
        "albums": len(albums),
        "volume": round(total_vol, 2),
        "created": created,
        "updated": updated,
    }


def main() -> None:
    from .database import SessionLocal, init_db

    init_db()
    with SessionLocal() as db:
        print("Свод по бетону:", load_concrete(db))


if __name__ == "__main__":
    main()
