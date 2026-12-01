"""Whether English translations are shown beside a case's conversations (lx-transview, 1 Dec 2026).

``phone_translation_views``: one row for the case (``thread_key`` empty) and one per conversation a person switched
on or off. No row means off. Showing is a choice; translating in the background goes on either way, so Spanish
text stays searchable in English. New table; no existing row changes.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261201_translation_views"
down_revision = "20261130_phone_media_auto"
branch_labels = None
depends_on = None


def upgrade():
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "phone_translation_views",
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("thread_key", sa.Text(), primary_key=True, server_default=""),
        sa.Column("shown", sa.Boolean(), nullable=False),
        sa.Column("updated_by", uuid, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade():
    op.drop_table("phone_translation_views")
