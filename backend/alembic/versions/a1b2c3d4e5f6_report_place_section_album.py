"""shift_reports: место выполнения работ (section_id, album_id)

Revision ID: a1b2c3d4e5f6
Revises: f7a8b9c0d1e2
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = "a1b2c3d4e5f6"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("shift_reports") as batch_op:
        batch_op.add_column(sa.Column("section_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("album_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_shift_reports_section_id", ["section_id"])
        batch_op.create_index("ix_shift_reports_album_id", ["album_id"])
        batch_op.create_foreign_key(
            "fk_shift_reports_section_id", "sections", ["section_id"], ["id"])
        batch_op.create_foreign_key(
            "fk_shift_reports_album_id", "drawing_albums", ["album_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("shift_reports") as batch_op:
        batch_op.drop_constraint("fk_shift_reports_album_id", type_="foreignkey")
        batch_op.drop_constraint("fk_shift_reports_section_id", type_="foreignkey")
        batch_op.drop_index("ix_shift_reports_album_id")
        batch_op.drop_index("ix_shift_reports_section_id")
        batch_op.drop_column("album_id")
        batch_op.drop_column("section_id")
