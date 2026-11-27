"""shift_material_items: ручные материалы прораба (manual_name, verified_at, verified_by_id)

Прораб может вписать материал вручную, если его нет в базе «Материалы».
Такая запись попадает в справочник только после проверки отчёта инженером.

Revision ID: b7c4d91ae2f3
Revises: a1b2c3d4e5f6
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa

revision = "b7c4d91ae2f3"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("shift_material_items") as batch_op:
        batch_op.add_column(sa.Column("manual_name", sa.String(255), nullable=True))
        batch_op.add_column(sa.Column("verified_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("verified_by_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_shift_material_items_verified_by_id", "users",
            ["verified_by_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("shift_material_items") as batch_op:
        batch_op.drop_constraint("fk_shift_material_items_verified_by_id", type_="foreignkey")
        batch_op.drop_column("verified_by_id")
        batch_op.drop_column("verified_at")
        batch_op.drop_column("manual_name")
