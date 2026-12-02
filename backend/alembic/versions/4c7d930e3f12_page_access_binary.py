"""Open previously link-only pages in navigation."""
from alembic import op
from app.page_mode_upgrade import upgrade_page_modes

revision = "4c7d930e3f12"
down_revision = "9ab5724c7e10"
branch_labels = None
depends_on = None


def upgrade():
    upgrade_page_modes(op.get_bind())


def downgrade():
    # Both existing menu rules and migrated rules are open; do not guess which
    # pages an administrator previously hid from the menu.
    pass
