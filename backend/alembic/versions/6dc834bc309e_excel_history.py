"""Add confirmed Excel history editions and original row references."""

import sqlalchemy as sa
from alembic import op

revision = "6dc834bc309e"
down_revision = "d1db90c3a712"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "excel_history_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("site_id", sa.Integer(), sa.ForeignKey("sites.id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("applied_at", sa.DateTime(), nullable=False),
        sa.Column("applied_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("issues", sa.JSON(), nullable=False),
        sa.UniqueConstraint("site_id", "kind", name="uq_excel_history_site_kind"),
    )
    op.create_index("ix_excel_history_batches_site_id", "excel_history_batches", ["site_id"])
    op.create_table(
        "excel_history_rows",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("batch_id", sa.Integer(), sa.ForeignKey("excel_history_batches.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("drawing_albums.id"), nullable=False),
        sa.Column("stream", sa.String(16), nullable=False),
        sa.Column("sheet", sa.String(64), nullable=False),
        sa.Column("row_no", sa.Integer(), nullable=False),
        sa.Column("record_date", sa.Date()),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.UniqueConstraint("batch_id", "stream", "row_no", name="uq_excel_history_source_row"),
    )
    op.create_index("ix_excel_history_rows_batch_id", "excel_history_rows", ["batch_id"])
    op.create_index("ix_excel_history_album_stream_date", "excel_history_rows", ["album_id", "stream", "record_date"])


def downgrade():
    op.drop_table("excel_history_rows")
    op.drop_table("excel_history_batches")
