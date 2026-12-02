"""One-time data conversion for the removed link-only page mode."""
from sqlalchemy import JSON, Integer, String, column, select, table, update


access_roles = table(
    "access_roles",
    column("code", String),
    column("page_modes", JSON),
    column("revision", Integer),
)


def normalize_page_modes(modes):
    return {path: "menu" if mode == "link" else mode for path, mode in (modes or {}).items()}


def upgrade_page_modes(connection):
    # Serialize against role edits, including during parallel worker startup.
    connection.execute(update(access_roles).where(access_roles.c.code == "admin")
                       .values(revision=access_roles.c.revision))
    rows = list(connection.execute(select(access_roles.c.code, access_roles.c.page_modes, access_roles.c.revision)))
    for row in rows:
        if any(mode == "link" for mode in (row.page_modes or {}).values()):
            connection.execute(update(access_roles).where(access_roles.c.code == row.code).values(
                page_modes=normalize_page_modes(row.page_modes),
                revision=row.revision + 1,
            ))
