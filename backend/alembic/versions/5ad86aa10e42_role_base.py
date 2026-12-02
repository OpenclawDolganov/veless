"""Store the chosen built-in role used for permissions."""
import sqlalchemy as sa
from alembic import op

revision = "5ad86aa10e42"
down_revision = "2ec43ce896bf"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("access_roles", sa.Column("base_role", sa.String(16), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT COUNT(*) FROM access_roles WHERE base_role IS NOT NULL")):
        raise RuntimeError("Remove or restore base role settings from backup before downgrading")
    op.drop_column("access_roles", "base_role")
