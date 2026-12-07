"""Store the selected progress columns for a drawing album."""

from alembic import op
import sqlalchemy as sa

revision = "f2812a90cb01"
down_revision = "eb7496d121fe"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "album_progress_layouts",
        sa.Column("album_id", sa.Integer, sa.ForeignKey("drawing_albums.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("columns", sa.JSON, nullable=False),
    )


def downgrade():
    op.drop_table("album_progress_layouts")
