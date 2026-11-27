"""Набор 15 — фотофиксация через Telegram-бота (Задача 5): привязка, права,
архив photos_archive + хранилище; веб-приложение не изменено."""
from __future__ import annotations

import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _harness import Suite, run  # noqa: E402

BACKEND = pathlib.Path(__file__).resolve().parents[2] / "backend"
TEST_DB = BACKEND / "data" / "test_veles.db"


def body(s: Suite) -> None:
    eng = s.client("engineer")
    adm = s.client("admin")

    sys.path.insert(0, str(BACKEND))
    os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB}"
    os.environ["STORAGE_BACKEND"] = "filesystem"
    os.environ["STORAGE_DIR"] = str(BACKEND / "data" / "test_storage")
    os.environ.pop("TELEGRAM_BOT_TOKEN", None)

    try:
        from sqlalchemy import select

        from app.database import SessionLocal
        from app.models import Photo, User, WorkFact
        from app.services import photo_archive as pa
        from app.storage import get_storage
    except Exception as exc:  # noqa: BLE001
        s.check("импорт сервисов фото-архива", False, f"{type(exc).__name__}: {exc}")
        return

    # ------------------------------------------------------------------ #
    s.section("привязка telegram_id через одноразовый код")
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.username == "prorab"))
        other = db.scalar(select(User).where(User.username == "prorab2"))
        owner_id, other_id = owner.id, other.id
        fact = db.scalar(select(WorkFact).where(WorkFact.foreman_id == owner.id)
                         .order_by(WorkFact.id.desc()))
        fact_id = fact.id if fact else None
        s.check("в тестовой БД есть прораб и его факт", owner is not None and fact is not None)
        code = pa.issue_link_code(db, owner)
        s.check("код выдан", len(code) >= 8, code)
        user = pa.link_telegram(db, code, 777001)
        s.eq("привязан нужный пользователь", user.id, owner.id)
        try:
            pa.link_telegram(db, code, 777002)
            s.check("повторное использование кода отклонено", False)
        except PermissionError:
            s.check("повторное использование кода отклонено", True)
        linked = pa.user_by_telegram(db, 777001)
        s.eq("user_by_telegram находит пользователя", linked.id if linked else None, owner_id)

    # ------------------------------------------------------------------ #
    s.section("права: только свои факты")
    with SessionLocal() as db:
        fact = db.get(WorkFact, fact_id)
        owner = db.get(User, owner_id)
        other = db.get(User, other_id)
        admin = db.scalar(select(User).where(User.role == "admin"))
        s.check("владелец может прикрепить", pa.can_attach(db, owner, fact))
        s.check("чужой прораб не может", not pa.can_attach(db, other, fact))
        s.check("администратор может (служебный архив)", pa.can_attach(db, admin, fact))

    # ------------------------------------------------------------------ #
    s.section("attach_photo: архив + хранилище")
    blob = b"\xff\xd8\xff\xe0" + b"jpeg-payload" * 40
    with SessionLocal() as db:
        fact = db.get(WorkFact, fact_id)
        owner = db.get(User, owner_id)
        other = db.get(User, other_id)
        row = pa.attach_photo(db, owner, fact, blob, "tg_test.jpg",
                              caption="скрытая работа")
        s.check("запись photos_archive создана", row.id > 0, str(row.id))
        s.eq("привязка к факту", row.fact_id, fact.id)
        s.eq("размер сохранён", row.size_bytes, len(blob))
        s.check("файл в хранилище", get_storage().exists(row.storage_key))
        s.check("помечено archived", row.archived is True)
        s.eq("is_hidden_work из факта", row.is_hidden_work, bool(fact.is_hidden))
        saved = get_storage().get(row.storage_key)
        s.eq("содержимое файла совпадает", saved, blob)
        try:
            pa.attach_photo(db, other, fact, blob, "tg_bad.jpg")
            s.check("чужое фото отклонено (403-логика)", False)
        except PermissionError:
            s.check("чужое фото отклонено (403-логика)", True)
        archive_id = row.id

    # ------------------------------------------------------------------ #
    s.section("веб-приложение не изменилось")
    r = adm.get("/api/photos", params={"limit": 50})
    if s.status("архивный API как прежде (200)", r, 200):
        ids = [p["id"] for p in r.json().get("items", r.json() if isinstance(r.json(), list) else [])]
        s.check("фото бота видно в служебном архиве", archive_id in ids, str(ids[:6]))
    s.check("архивный API помечен enabled_in_ui=False",
            r.json().get("enabled_in_ui") is False, str(r.json().get("enabled_in_ui")))
    root = pathlib.Path(__file__).resolve().parents[2]
    app_jsx = (root / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
    layout_jsx = (root / "frontend" / "src" / "components" / "Layout.jsx").read_text(encoding="utf-8")
    s.check("в вебе нет маршрута /photos", '"/photos"' not in app_jsx
            and "'/photos'" not in app_jsx)
    s.check("в меню веба нет фото-пункта", "photos" not in layout_jsx.lower())

    # ------------------------------------------------------------------ #
    s.section("бот без токена завершается корректно")
    import io as _io
    from contextlib import redirect_stdout

    from app import telegram_bot

    argv_old = sys.argv
    sys.argv = ["app.telegram_bot"]
    try:
        with redirect_stdout(_io.StringIO()):
            rc = telegram_bot.main()
        s.eq("main() без TELEGRAM_BOT_TOKEN → 0", rc, 0)
    finally:
        sys.argv = argv_old

    for c in (eng, adm):
        c.close()


if __name__ == "__main__":
    sys.exit(run(Suite("s15_photo_bot",
                       "Фотофиксация через Telegram-бота: привязка, права, архив"), body))
