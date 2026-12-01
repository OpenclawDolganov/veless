"""Track whether rollcall hours were entered manually."""
from alembic import op
import sqlalchemy as sa

revision = "d0e1f2a3b4c5"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("shift_rollcall", sa.Column("hours_manual", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("shift_rollcall", "hours_manual")
