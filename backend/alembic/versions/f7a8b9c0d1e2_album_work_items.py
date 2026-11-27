"""album_work_items: ведомость объёмов работ альбома РД (позиция = вид работы + план)

Revision ID: f7a8b9c0d1e2
Revises: e6f9a3b72c8d
Create Date: 2026-11-03
"""
from alembic import op
import sqlalchemy as sa

revision = "f7a8b9c0d1e2"
down_revision = "e6f9a3b72c8d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "album_work_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("album_id", sa.Integer(),
                  sa.ForeignKey("drawing_albums.id"), nullable=False),
        sa.Column("work_type_id", sa.Integer(),
                  sa.ForeignKey("work_types.id"), nullable=False),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("units.id"), nullable=True),
        sa.Column("planned_volume", sa.Float(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("album_id", "work_type_id", name="uq_album_work_item"),
    )
    op.create_index("ix_album_work_items_album_id", "album_work_items", ["album_id"])


def downgrade() -> None:
    op.drop_index("ix_album_work_items_album_id", table_name="album_work_items")
    op.drop_table("album_work_items")
