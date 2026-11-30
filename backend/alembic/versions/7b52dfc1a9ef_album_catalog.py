"""Album material plans, site catalog and manual report item decisions."""

from alembic import op
import sqlalchemy as sa

revision = "7b52dfc1a9ef"
down_revision = "ebf712a90c41"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "album_material_items",
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("drawing_albums.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("material_id", sa.Integer(), sa.ForeignKey("materials.id"), primary_key=True),
        sa.Column("unit_id", sa.Integer(), sa.ForeignKey("units.id"), nullable=False),
        sa.Column("planned_quantity", sa.Float(), nullable=False),
        sa.Column("note", sa.Text()),
    )
    for name, key, ref in (
        ("site_catalog_works", "work_type_id", "work_types.id"),
        ("site_catalog_materials", "material_id", "materials.id"),
    ):
        op.create_table(
            name,
            sa.Column("site_id", sa.Integer(), sa.ForeignKey("sites.id", ondelete="CASCADE"), primary_key=True),
            sa.Column(key, sa.Integer(), sa.ForeignKey(ref, ondelete="CASCADE"), primary_key=True),
        )
    for table in ("work_types", "materials"):
        op.add_column(table, sa.Column("catalog_only", sa.Boolean()))
    op.add_column("shift_material_items", sa.Column("review_rejection", sa.Text()))
    with op.batch_alter_table("shift_work_items") as batch:
        batch.alter_column("work_type_id", existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column("manual_name", sa.String(255)))
        batch.add_column(sa.Column("manual_unit_id", sa.Integer()))
        batch.add_column(sa.Column("verified_at", sa.DateTime()))
        batch.add_column(sa.Column("verified_by_id", sa.Integer()))
        batch.add_column(sa.Column("review_rejection", sa.Text()))
        batch.create_foreign_key("fk_shift_work_manual_unit", "units", ["manual_unit_id"], ["id"])
        batch.create_foreign_key("fk_shift_work_verified_by", "users", ["verified_by_id"], ["id"])


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM shift_work_items WHERE work_type_id IS NULL LIMIT 1"
    )).first():
        raise RuntimeError("Resolve manual work items before downgrading.")
    with op.batch_alter_table("shift_work_items", naming_convention={
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }) as batch:
        batch.drop_constraint("fk_shift_work_manual_unit", type_="foreignkey")
        batch.drop_constraint("fk_shift_work_verified_by", type_="foreignkey")
        for col in ("manual_name", "manual_unit_id", "verified_at", "verified_by_id", "review_rejection"):
            batch.drop_column(col)
        batch.alter_column("work_type_id", existing_type=sa.Integer(), nullable=False)
    op.drop_column("shift_material_items", "review_rejection")
    for table in ("work_types", "materials"):
        op.drop_column(table, "catalog_only")
    for name in ("site_catalog_works", "site_catalog_materials", "album_material_items"):
        op.drop_table(name)
