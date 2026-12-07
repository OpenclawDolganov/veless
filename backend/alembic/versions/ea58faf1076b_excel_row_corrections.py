"""Allow corrections and reversible exclusions in the confirmed Excel journal."""

from alembic import op
import sqlalchemy as sa

revision = "ea58faf1076b"
down_revision = "f2812a90cb01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("excel_history_rows", sa.Column("original_values", sa.JSON(), nullable=True))
    op.add_column("excel_history_rows", sa.Column("is_excluded", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("excel_history_rows", "is_excluded")
    op.drop_column("excel_history_rows", "original_values")
