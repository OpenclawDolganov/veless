"""Подключение к БД: SQLite (локально) / PostgreSQL (прод-контур)."""
from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


_connect_args = {}
if settings.database_url.startswith("sqlite"):
    _connect_args["check_same_thread"] = False

engine = create_engine(
    settings.database_url,
    echo=settings.db_echo,
    future=True,
    pool_pre_ping=True,
    connect_args=_connect_args,
)


if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - инфраструктура
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Создание/актуализация схемы (первый старт).

    USE_ALEMBIC=0 (по умолчанию) — прежнее поведение: create_all + лёгкая
    авто-миграция: недостающие колонки моделей добавляются в существующие
    таблицы через ALTER TABLE (create_all новые колонки НЕ добавляет).
    USE_ALEMBIC=1 — схема управляется миграциями: alembic upgrade head.
    """
    from . import models  # noqa: F401  (регистрация таблиц)

    if settings.use_alembic:
        import pathlib

        from alembic import command
        from alembic.config import Config

        ini = pathlib.Path(__file__).resolve().parents[1] / "alembic.ini"
        cfg = Config(str(ini))
        cfg.set_main_option("sqlalchemy.url", settings.database_url)
        command.upgrade(cfg, "head")
        return
    Base.metadata.create_all(bind=engine)
    _auto_add_missing_columns()


def _auto_add_missing_columns() -> None:
    """Добавляет в существующие таблицы колонки, появившиеся в моделях.

    create_all создаёт только отсутствующие ТАБЛИЦЫ, но не новые КОЛОНКИ в
    уже существующих таблицах. Без этого шага после обновления кода на старой
    базе любой запрос к такой таблице падает с OperationalError
    («no such column …») → на сайте «Internal Server Error».
    """
    from sqlalchemy import inspect as sa_inspect, text

    insp = sa_inspect(engine)
    existing_tables = set(insp.get_table_names())
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue  # create_all её уже создал со всеми колонками
            db_cols = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in db_cols:
                    continue
                try:
                    coltype = col.type.compile(dialect=engine.dialect)
                except Exception:
                    coltype = "TEXT"
                conn.execute(text(
                    f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {coltype}'))
