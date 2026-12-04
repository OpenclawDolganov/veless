"""Track RD publication into the shared album catalog."""

from alembic import op
import sqlalchemy as sa

revision = "eb7496d121fe"
down_revision = "a64d8f7ec210"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "album_rd_publications",
        sa.Column("album_id", sa.Integer, sa.ForeignKey("drawing_albums.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("cipher_norm", sa.String(64), nullable=False, unique=True),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("revision", sa.String(16), nullable=False),
        sa.Column("options", sa.JSON, nullable=False),
        sa.Column("managed", sa.JSON, nullable=False),
    )


def downgrade():
    op.drop_table("album_rd_publications")
