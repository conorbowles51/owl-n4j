"""Whose money a case is about (fraud plan U1, lx-fraud2-u1-matter).

- ``financial_matters``: a matter's stable identity; its content is replayed from the case decision ledger.
- ``financial_matter_suggestions``: Loupe's suggestions for a matter, open until a person confirms or rejects them.
- ``financial_matter_builds``: when a case's suggestions were last built, and over which ledger.
- The case decision ledger gains the subject ``matter`` and the decision ``set_matter``.

The constraint lists are read from the database and extended, so values another migration added are kept.
"""
import re

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261213_financial_matters"
down_revision = "20261213_client_reports"
branch_labels = None
depends_on = None

NEW = {"ck_adjudications_subject_type": ("subject_type", ["matter"]),
       "ck_adjudications_decision": ("decision", ["set_matter"])}


def _values(conn, name):
    d = conn.execute(sa.text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n AND "
                             "conrelid = 'adjudications'::regclass"), {"n": name}).scalar()
    return re.findall(r"'([^']+)'::", d or "")


def _replace(conn, name, column, values):
    quoted = ", ".join("'%s'" % v for v in values)
    op.execute("ALTER TABLE adjudications DROP CONSTRAINT IF EXISTS %s" % name)
    op.execute("ALTER TABLE adjudications ADD CONSTRAINT %s CHECK (%s IN (%s))" % (name, column, quoted))


def upgrade():
    uuid = postgresql.UUID(as_uuid=True)
    case = lambda: sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    op.create_table(
        "financial_matters",
        sa.Column("id", uuid, primary_key=True),
        case(),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("created_by_name", sa.String(255), nullable=True),
        sa.Column("created_by_email", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("length(trim(title)) BETWEEN 1 AND 200", name="ck_financial_matters_title"),
    )
    op.create_index("ix_financial_matters_case", "financial_matters", ["case_id"])
    op.create_table(
        "financial_matter_suggestions",
        sa.Column("id", uuid, primary_key=True),
        case(),
        sa.Column("rule_id", sa.String(48), nullable=False),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_by", sa.String(255), nullable=True),
        sa.Column("resolved_by_email", sa.String(255), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_reason", sa.Text(), nullable=True),
        sa.Column("matter_id", uuid, nullable=True),
        sa.Column("adjudication_id", uuid, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('open', 'confirmed', 'rejected', 'gone')", name="ck_financial_matter_suggestions_status"),
        sa.UniqueConstraint("case_id", "rule_id", "key", name="uq_financial_matter_suggestions_key"),
    )
    op.create_index("ix_financial_matter_suggestions_case", "financial_matter_suggestions", ["case_id", "status"])
    op.create_table(
        "financial_matter_builds",
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("fingerprint", sa.String(128), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("payments", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=True),
    )
    conn = op.get_bind()
    for name, (column, add) in NEW.items():
        have = _values(conn, name)
        if not have:
            raise RuntimeError("constraint %s not found on adjudications" % name)
        _replace(conn, name, column, have + [v for v in add if v not in have])


def downgrade():
    conn = op.get_bind()
    for name, (column, add) in NEW.items():
        _replace(conn, name, column, [v for v in _values(conn, name) if v not in add])
    op.drop_table("financial_matter_builds")
    op.drop_table("financial_matter_suggestions")
    op.drop_table("financial_matters")
