"""Add a work mode to configurable roles."""
import sqlalchemy as sa
from alembic import op

revision = "2ec43ce896bf"
down_revision = "76fb8a52cd91"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("access_roles", sa.Column("work_mode", sa.String(7), nullable=True))


def downgrade():
    op.drop_column("access_roles", "work_mode")
