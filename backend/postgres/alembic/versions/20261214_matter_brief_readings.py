"""The investigator's brief on a matter (fraud plan U1B, lx-fraud2-brief).

- ``financial_matter_brief_readings``: a model's reading of one version of a matter's brief. The brief's versions and
  the points a person confirmed, changed or dropped are matter decisions in the case decision ledger, so they need no
  table of their own.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261214_matter_brief_readings"
down_revision = "20261213_financial_matters"
branch_labels = None
depends_on = None


def upgrade():
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "financial_matter_brief_readings",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("matter_id", uuid, sa.ForeignKey("financial_matters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("brief_version", sa.Integer(), nullable=False),
        sa.Column("brief_text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("provider", sa.String(48), nullable=True),
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("items", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("left_out", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("usage", postgresql.JSONB(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("requested_by_name", sa.String(255), nullable=True),
        sa.Column("requested_by_email", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('read', 'failed')", name="ck_financial_matter_brief_readings_status"),
    )
    op.create_index("ix_financial_matter_brief_readings_matter", "financial_matter_brief_readings", ["matter_id", "created_at"])


def downgrade():
    op.drop_table("financial_matter_brief_readings")
