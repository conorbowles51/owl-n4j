"""Whether English translations are shown beside a case's conversations (lx-transview, 1 Dec 2026).

``phone_translation_views``: one row for the case (``thread_key`` empty, no person), set by someone who can edit the
case, and one per person and conversation that person switched on or off for themselves (a person who can only view
the case can still read it with the English). No row means off. Showing is a choice; translating in the background
goes on either way, so Spanish text stays searchable in English. New table; no existing row changes.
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
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
        sa.Column("thread_key", sa.Text(), nullable=False, server_default=""),
        sa.Column("shown", sa.Boolean(), nullable=False),
        sa.Column("updated_by", uuid, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.execute("CREATE UNIQUE INDEX ux_phone_translation_views ON phone_translation_views (case_id, thread_key, "
               "coalesce(user_id, '00000000-0000-0000-0000-000000000000'::uuid))")


def downgrade():
    op.drop_table("phone_translation_views")
