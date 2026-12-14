"""A person's decisions on the leads of the Review step (fraud plan U2, lx-fraud2-u2-leads).

- ``financial_lead_decisions``: append-only; explained, unexplained, needs a record, or reopened, on payments a lead
  lists, with who, when, why and the authority item an explanation rests on.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261214_lead_decisions"
down_revision = "20261214_matter_brief_readings"
branch_labels = None
depends_on = None


def upgrade():
    uuid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "financial_lead_decisions",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("matter_id", uuid, sa.ForeignKey("financial_matters.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id", sa.String(64), nullable=False),
        sa.Column("check_key", sa.String(48), nullable=False),
        sa.Column("transaction_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("decision", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("reason_kind", sa.String(16), nullable=False, server_default="typed"),
        sa.Column("basis", postgresql.JSONB(), nullable=True),
        sa.Column("actor_name", sa.String(255), nullable=False),
        sa.Column("actor_email", sa.String(255), nullable=True),
        sa.Column("actor_user_id", uuid, nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("decision IN ('explained', 'unexplained', 'needs_record', 'reopened')",
                           name="ck_financial_lead_decisions_decision"),
        sa.CheckConstraint("length(trim(reason)) BETWEEN 1 AND 4000", name="ck_financial_lead_decisions_reason"),
    )
    op.create_index("ix_financial_lead_decisions_matter", "financial_lead_decisions", ["matter_id", "recorded_at"])


def downgrade():
    op.drop_table("financial_lead_decisions")
