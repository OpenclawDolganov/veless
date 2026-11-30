"""Track quantities by a construction or specification group of an RD album."""
from alembic import op
import sqlalchemy as sa

from app.album_construction_schema import downgrade_scopes, upgrade_scopes

revision = "94c321ba870e"
down_revision = "7b52dfc1a9ef"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "album_constructions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("album_id", sa.Integer(), sa.ForeignKey("drawing_albums.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("designation", sa.String(64), nullable=False),
        sa.Column("designation_key", sa.String(255), nullable=False),
        sa.Column("is_group", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("album_id", "designation_key", name="uq_album_construction_designation"),
    )
    op.create_table(
        "album_construction_members",
        sa.Column("group_id", sa.Integer(), sa.ForeignKey("album_constructions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("member_id", sa.Integer(), sa.ForeignKey("album_constructions.id", ondelete="CASCADE"), primary_key=True),
    )
    upgrade_scopes(op)


def downgrade():
    downgrade_scopes(op)
    op.drop_table("album_construction_members")
    op.drop_table("album_constructions")
