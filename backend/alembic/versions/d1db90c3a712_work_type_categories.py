"""Normalize work type categories while retaining the downgrade column."""

import sqlalchemy as sa
from alembic import op

revision = "d1db90c3a712"
down_revision = "a83f6ed205bc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "work_type_categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(64), nullable=False, unique=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime()),
    )
    op.execute("ALTER TABLE work_types ADD COLUMN category_id "
               "INTEGER REFERENCES work_type_categories(id)")
    op.create_index("ix_work_types_category_id", "work_types", ["category_id"])
    op.execute("""
        INSERT INTO work_type_categories (name, updated_at)
        SELECT DISTINCT category, CURRENT_TIMESTAMP FROM work_types
        WHERE category IS NOT NULL AND category <> ''
    """)
    op.execute("""
        UPDATE work_types SET category_id = (
            SELECT id FROM work_type_categories WHERE name = work_types.category
        )
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE work_types SET category = (
            SELECT name FROM work_type_categories WHERE id = work_types.category_id
        )
    """)
    op.drop_index("ix_work_types_category_id", table_name="work_types")
    op.drop_column("work_types", "category_id")
    op.drop_table("work_type_categories")
