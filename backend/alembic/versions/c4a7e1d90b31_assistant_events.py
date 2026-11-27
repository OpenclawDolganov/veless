"""assistant_events: события виртуального помощника

Revision ID: c4a7e1d90b31
Revises: 52eb7dff8db6
Create Date: 2026-10-31
"""
from alembic import op
import sqlalchemy as sa

revision = "c4a7e1d90b31"
down_revision = "52eb7dff8db6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=True),
        sa.Column("scenario", sa.String(length=16), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False, server_default="feedback"),
        sa.Column("item_key", sa.String(length=128), nullable=False),
        sa.Column("target", sa.String(length=64), nullable=True),
        sa.Column("provider", sa.String(length=16), nullable=False, server_default="rules"),
        sa.Column("accepted", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_assistant_events_user_id", "assistant_events", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_assistant_events_user_id", table_name="assistant_events")
    op.drop_table("assistant_events")
