"""Add configurable roles, custom pages and publication history."""
import sqlalchemy as sa
from alembic import op

revision = "df18fe63ce40"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "access_roles",
        sa.Column("code", sa.String(16), primary_key=True),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("permissions", sa.JSON(), nullable=False),
        sa.Column("page_modes", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.create_table(
        "custom_pages",
        sa.Column("slug", sa.String(48), primary_key=True),
        sa.Column("draft", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("published", sa.Integer()),
    )
    op.create_table(
        "custom_page_versions",
        sa.Column("slug", sa.String(48), sa.ForeignKey("custom_pages.slug"), primary_key=True),
        sa.Column("number", sa.Integer(), primary_key=True),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade():
    # The old API cannot represent custom role assignments.
    connection = op.get_bind()
    if connection.scalar(sa.text(
        "SELECT COUNT(*) FROM users WHERE role NOT IN ('admin', 'engineer', 'manager', 'foreman')"
    )):
        raise RuntimeError("Reassign users with custom roles before downgrading")
    op.drop_table("custom_page_versions")
    op.drop_table("custom_pages")
    op.drop_table("access_roles")
