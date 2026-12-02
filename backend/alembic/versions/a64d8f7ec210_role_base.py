"""Add a base action role to configurable roles."""
import sqlalchemy as sa
from alembic import op

revision = "a64d8f7ec210"
down_revision = "2ec43ce896bf"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("access_roles", sa.Column("base_role", sa.String(16), nullable=True))


def downgrade():
    op.drop_column("access_roles", "base_role")
