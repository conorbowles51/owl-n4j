"""Every voice note transcribed and every message not in English translated, by themselves (lx-mediaauto, 30 Nov 2026).

- ``phone_derived_texts.solo``: an automatic transcript drawn again on its own after a shared draw stopped, so a
  failure is stated against the file that failed (``derive._run_many``).
- ``phone_text_languages``: the language identified for each message and machine text, the text it was identified
  from (its SHA-256), the detector and its version, and over what it was decided (the message itself, its
  conversation, or its script). The automatic translation pass reads it to queue only texts not in English; a
  language with no model on this server is counted from it and named on screen.
- ``phone_translations`` gains ``language_given`` and ``decided_over`` (an automatic translation names the language
  it was told to translate from, and why), ``automatic``, and a person's correction and confirmation, the same
  columns as ``phone_derived_texts`` (07 4.6): the machine translation stays in ``text`` and stays shown; only the
  corrected text is searched.
- The case decision ledger gains the subject ``phone_translation``.

The constraint list is read from the database and extended, so values another migration added are kept.
"""
import re

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261130_phone_media_auto"
down_revision = "20261125_phone_mentions"
branch_labels = None
depends_on = None

SUBJECT = ("ck_adjudications_subject_type", "subject_type", "phone_translation")

TRANSLATION_COLUMNS = (
    ("language_given", sa.Text()), ("decided_over", sa.Text()),
    ("corrected_text", sa.Text()), ("corrected_text_folded", sa.Text()),
    ("corrected_at", sa.DateTime(timezone=True)), ("corrected_by_name", sa.Text()),
    ("corrected_by_user_id", postgresql.UUID(as_uuid=True)), ("correction_reason", sa.Text()),
    ("correction_decision_id", postgresql.UUID(as_uuid=True)),
    ("confirmed_at", sa.DateTime(timezone=True)), ("confirmed_by_name", sa.Text()),
    ("confirmed_by_user_id", postgresql.UUID(as_uuid=True)), ("confirm_decision_id", postgresql.UUID(as_uuid=True)),
)


def _values(conn, name):
    d = conn.execute(sa.text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n AND "
                             "conrelid = 'adjudications'::regclass"), {"n": name}).scalar()
    return re.findall(r"'([^']+)'::", d or "")


def _replace(name, column, values):
    quoted = ", ".join("'%s'" % v for v in values)
    op.execute("ALTER TABLE adjudications DROP CONSTRAINT IF EXISTS %s" % name)
    op.execute("ALTER TABLE adjudications ADD CONSTRAINT %s CHECK (%s IN (%s))" % (name, column, quoted))


def upgrade():
    op.add_column("phone_derived_texts", sa.Column("solo", sa.Boolean(), nullable=False, server_default=sa.false()))
    for name, type_ in TRANSLATION_COLUMNS:
        op.add_column("phone_translations", sa.Column(name, type_, nullable=True))
    op.add_column("phone_translations", sa.Column("automatic", sa.Boolean(), nullable=False,
                                                  server_default=sa.false()))
    op.create_table(
        "phone_text_languages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("case_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("extraction_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_key", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_sha256", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("language", sa.Text(), nullable=True),
        sa.Column("language_name", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("decided_over", sa.Text(), nullable=True),
        sa.Column("letters", sa.Integer(), nullable=True),
        sa.Column("detector", sa.Text(), nullable=True),
        sa.Column("detector_version", sa.Text(), nullable=True),
        sa.Column("rule_version", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("uq_phone_text_languages_source", "phone_text_languages",
                    ["case_id", "source_type", "source_key"], unique=True)
    op.create_index("ix_phone_text_languages_language", "phone_text_languages", ["case_id", "outcome", "language"])
    conn = op.get_bind()
    name, column, add = SUBJECT
    have = _values(conn, name)
    if not have:
        raise RuntimeError("constraint %s not found on adjudications" % name)
    _replace(name, column, have + ([add] if add not in have else []))


def downgrade():
    conn = op.get_bind()
    name, column, add = SUBJECT
    _replace(name, column, [v for v in _values(conn, name) if v != add])
    op.drop_table("phone_text_languages")
    op.drop_column("phone_translations", "automatic")
    for name, _ in reversed(TRANSLATION_COLUMNS):
        op.drop_column("phone_translations", name)
    op.drop_column("phone_derived_texts", "solo")
