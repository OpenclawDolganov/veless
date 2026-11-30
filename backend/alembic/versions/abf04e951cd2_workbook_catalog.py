"""Link confirmed workbook rows to shared catalog identities."""
from alembic import op
import sqlalchemy as sa

revision = "abf04e951cd2"
down_revision = "94c321ba870e"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("workbook_catalog_links"):
        op.create_table("workbook_catalog_links",
            sa.Column("row_id", sa.Integer, sa.ForeignKey("excel_history_rows.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("construction_id", sa.Integer, sa.ForeignKey("album_constructions.id")),
            sa.Column("material_id", sa.Integer, sa.ForeignKey("materials.id")),
            sa.Column("work_type_id", sa.Integer, sa.ForeignKey("work_types.id")),
            sa.Column("position_id", sa.Integer, sa.ForeignKey("rebar_positions.id"), index=True))


def downgrade():
    op.drop_table("workbook_catalog_links")
