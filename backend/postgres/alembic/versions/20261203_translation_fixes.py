"""Fixing translations for counsel (pd-trans, 3 Dec 2026).

- ``phone_translations.doubts``: the words the model was unsure of, from its own token probabilities (``None``: not
  scored yet), with ``doubt_min`` (the lowest word probability) and ``doubt_scorer`` (how they were scored).
- ``phone_translation_rules``: a person's word rule ("taller" as "garage") for a case, with who made it and when,
  and who undid it and when.
- ``phone_translation_edits``: every change to a translation's English in use (a person's correction, a rule's
  change, an undo), with the text before and after, so each one can be undone. The machine's English is never
  changed: it stays in ``phone_translations.text``.
- ``phone_translation_settings``: per case, whether Spanish is translated as each phone is read or only when someone
  asks. No row: as each phone is read (the behaviour before this table).
- ``phone_translation_views.mode``: "only" shows the English in place of the original; else beside it.

New columns are nullable and new tables are empty: no existing row changes.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261203_translation_fixes"
down_revision = "20261204_phone_file_traits"
branch_labels = None
depends_on = None


def upgrade():
    uuid = postgresql.UUID(as_uuid=True)
    jsonb = postgresql.JSONB()
    op.add_column("phone_translations", sa.Column("doubts", jsonb, nullable=True))
    op.add_column("phone_translations", sa.Column("doubt_min", sa.Float(), nullable=True))
    op.add_column("phone_translations", sa.Column("doubt_scorer", sa.Text(), nullable=True))
    op.add_column("phone_translations", sa.Column("rule_id", uuid, nullable=True))
    op.add_column("phone_translation_views", sa.Column("mode", sa.Text(), nullable=True))
    op.create_table(
        "phone_translation_rules",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("language", sa.Text(), nullable=False),
        sa.Column("source_word", sa.Text(), nullable=False),
        sa.Column("source_folded", sa.Text(), nullable=False),
        sa.Column("machine_english", sa.Text(), nullable=False),
        sa.Column("english", sa.Text(), nullable=False),
        sa.Column("created_by_user_id", uuid, nullable=True),
        sa.Column("created_by_name", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("lines_changed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lines_left", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_by_user_id", uuid, nullable=True),
        sa.Column("undone_by_name", sa.Text(), nullable=True),
    )
    op.create_index("ix_phone_translation_rules_case", "phone_translation_rules", ["case_id", "source_folded"])
    op.create_table(
        "phone_translation_edits",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("translation_id", uuid, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("rule_id", uuid, nullable=True),
        sa.Column("before_text", sa.Text(), nullable=True),
        sa.Column("after_text", sa.Text(), nullable=True),
        sa.Column("user_id", uuid, nullable=True),
        sa.Column("user_name", sa.Text(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_by_name", sa.Text(), nullable=True),
        sa.CheckConstraint("kind IN ('person', 'rule', 'undo')", name="ck_phone_translation_edits_kind"),
    )
    op.create_index("ix_phone_translation_edits_translation", "phone_translation_edits", ["translation_id", "id"])
    op.create_index("ix_phone_translation_edits_rule", "phone_translation_edits", ["rule_id"])
    op.create_table(
        "phone_translation_settings",
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("mode", sa.Text(), nullable=False),
        sa.Column("set_by_user_id", uuid, nullable=True),
        sa.Column("set_by_name", sa.Text(), nullable=True),
        sa.Column("set_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("mode IN ('every', 'asked')", name="ck_phone_translation_settings_mode"),
    )


def downgrade():
    op.drop_table("phone_translation_settings")
    op.drop_table("phone_translation_edits")
    op.drop_table("phone_translation_rules")
    op.drop_column("phone_translation_views", "mode")
    for c in ("rule_id", "doubt_scorer", "doubt_min", "doubts"):
        op.drop_column("phone_translations", c)
