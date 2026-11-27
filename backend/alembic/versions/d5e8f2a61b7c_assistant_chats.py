"""assistant_chats: история «вопросов к данным» виртуального помощника

Revision ID: d5e8f2a61b7c
Revises: c4a7e1d90b31
Create Date: 2026-10-31
"""
from alembic import op
import sqlalchemy as sa

revision = "d5e8f2a61b7c"
down_revision = "c4a7e1d90b31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_chats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=True),
        sa.Column("question", sa.String(length=2000), nullable=False),
        sa.Column("answer", sa.String(length=4000), nullable=False, server_default=""),
        sa.Column("context_digest", sa.String(length=255), nullable=True),
        sa.Column("model", sa.String(length=64), nullable=True),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_assistant_chats_user_id", "assistant_chats", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_assistant_chats_user_id", table_name="assistant_chats")
    op.drop_table("assistant_chats")
