"""Layered readings of an evidence file and what people said about them (triage/READING-FORMAT.md).
See migration 20261216_evidence_readings."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, LargeBinary, String, Text, UniqueConstraint, func, text)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from postgres.base import Base
from postgres.models.evidence import _jsonb_column


class EvidenceReading(Base):
    """One reading of one file, as it was made. A file read again gets a new row and the older one stays, no longer
    ``current``. ``text`` is the flat text as read; ``text_anchors`` say where each item's words are in it."""
    __tablename__ = "evidence_readings"
    __table_args__ = (
        Index("ix_evidence_readings_file", "evidence_file_id", "created_at"),
        Index("ix_evidence_readings_case", "case_id"),
        Index("uq_evidence_readings_current", "evidence_file_id", unique=True, postgresql_where=text("current"),
              sqlite_where=text("current")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    evidence_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False)
    engine_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    format_version: Mapped[int] = mapped_column(Integer, nullable=False)
    file: Mapped[dict] = mapped_column(_jsonb_column(), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_anchors: Mapped[list] = mapped_column(_jsonb_column(), nullable=False)
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
    current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    layers = relationship("EvidenceReadingLayer", cascade="all, delete-orphan", passive_deletes=True,
                          order_by="EvidenceReadingLayer.position")


class EvidenceReadingLayer(Base):
    """One kind of output from one program or model, with its items as they were made. Never changed."""
    __tablename__ = "evidence_reading_layers"
    __table_args__ = (UniqueConstraint("reading_id", "layer_id", name="uq_evidence_reading_layers_layer"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    reading_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_readings.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    layer_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    producer: Mapped[dict] = mapped_column(_jsonb_column(), nullable=False)
    notes: Mapped[list] = mapped_column(_jsonb_column(), nullable=False)
    items: Mapped[list] = mapped_column(_jsonb_column(), nullable=False)


class EvidenceImageVector(Base):
    """What image search compares: one picture, or one still of a video, as the numbers a model gave it, and its
    perceptual hash. Only the current reading's are kept; a search compares vectors of one ``model`` digest only."""
    __tablename__ = "evidence_image_vectors"
    __table_args__ = (Index("ix_evidence_image_vectors_case", "case_id", "model"),
                      Index("ix_evidence_image_vectors_file", "evidence_file_id"))

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    evidence_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False)
    reading_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_readings.id", ondelete="CASCADE"), nullable=False)
    frame_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    vector: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)  # little-endian float16, unit length
    phash: Mapped[str | None] = mapped_column(String(16), nullable=True)


class EvidenceReadingReview(Base):
    """What a person said about one item: confirmed, corrected, or their earlier word withdrawn. Rows are only added;
    the newest of an item counts. ``item_key`` names the item by its words and place, so the review still holds when the
    file is read again and gives the same item."""
    __tablename__ = "evidence_reading_reviews"
    __table_args__ = (
        CheckConstraint("verdict IN ('confirmed', 'corrected', 'withdrawn')", name="ck_evidence_reading_reviews_verdict"),
        Index("ix_evidence_reading_reviews_item", "evidence_file_id", "item_key", "number"),
        UniqueConstraint("evidence_file_id", "number", name="uq_evidence_reading_reviews_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    evidence_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    item_key: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    item: Mapped[dict] = mapped_column(_jsonb_column(), nullable=False)
    verdict: Mapped[str] = mapped_column(String(16), nullable=False)
    words: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_name: Mapped[str] = mapped_column(String(300), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
