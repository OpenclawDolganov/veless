"""Store the work planned at the start of a shift."""
from alembic import op
import sqlalchemy as sa

revision = 'c8d9e0f1a2b3'
down_revision = 'ad17fb1c2e04'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('shift_reports', sa.Column('rollcall_front', sa.Text(), nullable=True))
    op.add_column('shift_reports', sa.Column('rollcall_updated_at', sa.DateTime(), nullable=True))


def downgrade():
    op.drop_column('shift_reports', 'rollcall_updated_at')
    op.drop_column('shift_reports', 'rollcall_front')
