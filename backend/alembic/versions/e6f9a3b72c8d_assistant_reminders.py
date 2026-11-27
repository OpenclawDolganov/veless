"""assistant_reminders: журнал проактивных напоминаний помощника + opt-out

Revision ID: e6f9a3b72c8d
Revises: d5e8f2a61b7c
Create Date: 2026-10-31
"""
from alembic import op
import sqlalchemy as sa

revision = "e6f9a3b72c8d"
down_revision = "d5e8f2a61b7c"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_reminders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("occasion_key", sa.String(length=128), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="ok"),
        sa.Column("title", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.Column("ack_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("user_id", "kind", "occasion_key", "channel",
                            name="uq_assistant_reminder_occasion"),
    )
    op.create_index("ix_assistant_reminders_user_id", "assistant_reminders", ["user_id"])
    op.create_index("ix_assistant_reminders_sent_at", "assistant_reminders", ["sent_at"])
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column(
            "assistant_reminders", sa.Boolean(), nullable=False,
            server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("assistant_reminders")
    op.drop_index("ix_assistant_reminders_sent_at", table_name="assistant_reminders")
    op.drop_index("ix_assistant_reminders_user_id", table_name="assistant_reminders")
    op.drop_table("assistant_reminders")
