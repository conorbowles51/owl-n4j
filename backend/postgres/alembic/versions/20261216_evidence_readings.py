"""Layered readings of evidence files (triage plan section 14).

- ``evidence_readings``: one reading of one file as it was made; a file read again keeps its older ones.
- ``evidence_reading_layers``: the layers of a reading (printed lines, speech, scenes, ...), items as JSON.
- ``evidence_image_vectors``: what image search compares, one row a picture or still.
- ``evidence_reading_reviews``: what people confirmed, corrected or withdrew, only ever added to.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261216_evidence_readings"
down_revision = "20261214_lead_decisions"
branch_labels = None
depends_on = None


def upgrade():
    uuid, jsonb = postgresql.UUID(as_uuid=True), postgresql.JSONB()
    now = sa.func.now()
    op.create_table(
        "evidence_readings",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("evidence_file_id", uuid, sa.ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("engine_job_id", sa.String(64), nullable=True),
        sa.Column("format_version", sa.Integer(), nullable=False),
        sa.Column("file", jsonb, nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("text_anchors", jsonb, nullable=False),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
    )
    op.create_index("ix_evidence_readings_file", "evidence_readings", ["evidence_file_id", "created_at"])
    op.create_index("ix_evidence_readings_case", "evidence_readings", ["case_id"])
    op.create_index("uq_evidence_readings_current", "evidence_readings", ["evidence_file_id"], unique=True,
                    postgresql_where=sa.text("current"))
    op.create_table(
        "evidence_reading_layers",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("reading_id", uuid, sa.ForeignKey("evidence_readings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("layer_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("producer", jsonb, nullable=False),
        sa.Column("notes", jsonb, nullable=False),
        sa.Column("items", jsonb, nullable=False),
        sa.UniqueConstraint("reading_id", "layer_id", name="uq_evidence_reading_layers_layer"),
    )
    op.create_table(
        "evidence_image_vectors",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("evidence_file_id", uuid, sa.ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reading_id", uuid, sa.ForeignKey("evidence_readings.id", ondelete="CASCADE"), nullable=False),
        sa.Column("frame_ms", sa.Integer(), nullable=True),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("phash", sa.String(16), nullable=True),
    )
    op.create_index("ix_evidence_image_vectors_case", "evidence_image_vectors", ["case_id", "model"])
    op.create_index("ix_evidence_image_vectors_file", "evidence_image_vectors", ["evidence_file_id"])
    op.create_table(
        "evidence_reading_reviews",
        sa.Column("id", uuid, primary_key=True),
        sa.Column("case_id", uuid, sa.ForeignKey("cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("evidence_file_id", uuid, sa.ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("item_key", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("item", jsonb, nullable=False),
        sa.Column("verdict", sa.String(16), nullable=False),
        sa.Column("words", sa.Text(), nullable=True),
        sa.Column("actor_id", uuid, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_name", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.CheckConstraint("verdict IN ('confirmed', 'corrected', 'withdrawn')", name="ck_evidence_reading_reviews_verdict"),
        sa.UniqueConstraint("evidence_file_id", "number", name="uq_evidence_reading_reviews_number"),
    )
    op.create_index("ix_evidence_reading_reviews_item", "evidence_reading_reviews", ["evidence_file_id", "item_key", "number"])


def downgrade():
    op.drop_table("evidence_reading_reviews")
    op.drop_table("evidence_image_vectors")
    op.drop_table("evidence_reading_layers")
    op.drop_table("evidence_readings")
