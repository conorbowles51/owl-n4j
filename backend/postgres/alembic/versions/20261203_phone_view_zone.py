"""A person's own view zone for a case's phone times ("just for me", pd-found D).

The case time zone stays the case's choice (``case_display_settings``). This column holds the zone one person reads
the case in, when they chose one; null follows the case. One nullable column on ``phone_person_settings``; no
existing row changes.
"""
from alembic import op

revision = "20261203_phone_view_zone"
down_revision = "20261203_phone_unreadable_idx_again"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE phone_person_settings ADD COLUMN IF NOT EXISTS view_zone text")


def downgrade():
    op.execute("ALTER TABLE phone_person_settings DROP COLUMN IF EXISTS view_zone")
