"""Add a revocation generation for user tokens."""

import sqlalchemy as sa
from alembic import op

revision = "ebf712a90c41"
down_revision = "6dc834bc309e"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=True))
    op.execute("UPDATE users SET token_version = 0 WHERE token_version IS NULL")


def downgrade():
    op.drop_column("users", "token_version")
