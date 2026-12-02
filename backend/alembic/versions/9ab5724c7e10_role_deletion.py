"""Retain role identities after removal to prevent accidental reuse."""
import sqlalchemy as sa
from alembic import op

revision = "9ab5724c7e10"
down_revision = "df18fe63ce40"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("access_roles", sa.Column("is_deleted", sa.Boolean(),
                  nullable=True, server_default=sa.false()))


def downgrade():
    connection = op.get_bind()
    if connection.scalar(sa.text("SELECT COUNT(*) FROM access_roles WHERE is_deleted = true")):
        raise RuntimeError("Restore deleted roles from backup before downgrading")
    op.drop_column("access_roles", "is_deleted")
