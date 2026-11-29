"""Persist the report zone and distinguish inherited places from explicit ones."""
from alembic import op
import sqlalchemy as sa

revision = "a83f6ed205bc"
down_revision = "b7c4d91ae2f3"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("shift_reports") as batch:
        batch.add_column(sa.Column("zone_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_shift_reports_zone_id", "zones", ["zone_id"], ["id"])
    for table in ("shift_rollcall", "shift_work_items"):
        op.add_column(table, sa.Column("inherits_place", sa.Boolean(), nullable=True))


def downgrade():
    for table in ("shift_rollcall", "shift_work_items"):
        op.drop_column(table, "inherits_place")
    with op.batch_alter_table("shift_reports") as batch:
        batch.drop_constraint("fk_shift_reports_zone_id", type_="foreignkey")
        batch.drop_column("zone_id")
