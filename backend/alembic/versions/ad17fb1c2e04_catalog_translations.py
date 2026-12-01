"""Store daily report catalog translations separately from source names."""
import sqlalchemy as sa
from alembic import op

revision = "ad17fb1c2e04"
down_revision = "abf04e951cd2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "catalog_translations",
        sa.Column("kind", sa.String(16), primary_key=True),
        sa.Column("record_id", sa.Integer(), primary_key=True),
        sa.Column("language", sa.String(8), primary_key=True),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("text", sa.String(255), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.CheckConstraint("state IN ('draft', 'approved')", name="ck_catalog_translation_state"),
    )


def downgrade():
    op.drop_table("catalog_translations")
