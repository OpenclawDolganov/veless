"""Store the optional start page for each role."""
import sqlalchemy as sa
from alembic import op

revision = "76fb8a52cd91"
down_revision = "4c7d930e3f12"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("access_roles", sa.Column("start_page", sa.String(55), nullable=True))


def downgrade():
    op.drop_column("access_roles", "start_page")
