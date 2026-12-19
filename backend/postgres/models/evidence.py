from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
    JSON,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy import event
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from postgres.base import Base
from postgres.models.mixins import TimestampMixin


def _jsonb_column():
    return JSONB().with_variant(JSON(), "sqlite")


class EvidenceFolder(Base, TimestampMixin):
    __tablename__ = "evidence_folders"
    __table_args__ = (
        UniqueConstraint("case_id", "parent_id", "name", name="uq_evidence_folders_case_parent_name"),
        Index("ix_evidence_folders_case_id", "case_id"),
        Index("ix_evidence_folders_parent_id", "parent_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)

    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_folders.id", ondelete="CASCADE"),
        nullable=True,
    )

    disk_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    metadata_: Mapped[dict] = mapped_column("metadata", _jsonb_column(), server_default="{}", nullable=False)

    # Folder context & profile — used for LLM extraction prompt enrichment.
    # context_instructions: free-text context injected into entity extraction prompts.
    # mandatory_instructions: ordered list of one-line extraction rules.
    # profile_overrides: structured JSONB for additive profile settings
    #   (currently only special_entity_types).
    context_instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    mandatory_instructions: Mapped[list] = mapped_column(_jsonb_column(), server_default="[]", nullable=False)
    profile_overrides: Mapped[dict | None] = mapped_column("profile_overrides", _jsonb_column(), nullable=True)

    # Relationships
    case = relationship("Case", foreign_keys=[case_id])
    created_by = relationship("User", foreign_keys=[created_by_id])
    parent = relationship("EvidenceFolder", remote_side=[id], foreign_keys=[parent_id], back_populates="children")
    children = relationship("EvidenceFolder", foreign_keys=[parent_id], cascade="all, delete-orphan", back_populates="parent")
    files = relationship(
        "EvidenceFile",
        back_populates="folder",
        cascade="all, delete-orphan",
        foreign_keys="EvidenceFile.folder_id",
    )


class EvidenceFile(Base, TimestampMixin):
    __tablename__ = "evidence_files"
    __table_args__ = (
        UniqueConstraint('id', 'case_id', name='uq_evidence_file_case'),
        CheckConstraint(
            "status IN ('unprocessed', 'processing', 'processed', 'failed')",
            name="ck_evidence_files_status",
        ),
        Index("ix_evidence_files_case_id", "case_id"),
        Index("ix_evidence_files_folder_id", "folder_id"),
        Index("ix_evidence_files_sha256", "sha256"),
        Index("ix_evidence_files_case_status", "case_id", "status"),
        Index("ix_evidence_files_legacy_id", "legacy_id"),
        Index("ix_evidence_files_deleted", "id", postgresql_where=text("deleted_at IS NOT NULL")),
        Index("ix_evidence_files_source_type", "source_type"),
        Index("ix_evidence_files_case_source", "case_id", "source_type"),
        Index("ix_evidence_files_case_cellebrite_report", "case_id", "cellebrite_report_key"),
        # One live evidence row per phone file per case (07 section 6.4 item 4). A row in Deleted items does not
        # count, so the phone file can be added again; restoring that row is then refused (services/evidence_casebin.py).
        Index(
            "uq_evidence_files_case_phone_file", "case_id", "source_ref", unique=True,
            postgresql_where=text("source_type = 'phone_file' AND deleted_at IS NULL"),
            sqlite_where=text("source_type = 'phone_file' AND deleted_at IS NULL"),
        ),
        Index("ix_evidence_files_case_cellebrite_file", "case_id", "cellebrite_file_id"),
        Index("ix_evidence_files_case_cellebrite_model", "case_id", "cellebrite_model_id"),
        Index("ix_evidence_files_malware_waiting", "id", postgresql_where=text("malware_scan = 'waiting'"),
              sqlite_where=text("malware_scan = 'waiting'")),
        Index(
            "ix_evidence_files_case_cellebrite_source_report",
            "case_id",
            "source_type",
            "cellebrite_report_key",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
    )

    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_folders.id", ondelete="CASCADE"),
        nullable=True,
    )

    original_filename: Mapped[str] = mapped_column(String(512), nullable=False)
    stored_path: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="unprocessed")

    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,  # deleting a file looks up its duplicates (20261109_evidence_delete_fk_indexes)
    )

    # Deleted items (postgres/soft_delete.py): set while the file waits 30 days to be purged; every read hides it.
    # deleted_state keeps what the delete moved aside (graph recycle-bin keys, chunk states) for the restore.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    deleted_state: Mapped[dict | None] = mapped_column(_jsonb_column(), nullable=True)

    is_relevant: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    owner: Mapped[str | None] = mapped_column(String(255), nullable=True)

    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    legacy_id: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    engine_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcription: Mapped[str | None] = mapped_column(Text, nullable=True)
    transcription_segments: Mapped[list | None] = mapped_column(_jsonb_column(), nullable=True)
    transcription_speakers: Mapped[dict] = mapped_column(
        _jsonb_column(), server_default="{}", nullable=False
    )
    transcription_speaker_merges: Mapped[dict] = mapped_column(
        _jsonb_column(), server_default="{}", nullable=False
    )
    entity_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relationship_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    processing_stale: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    last_processed_profile_snapshot: Mapped[dict | None] = mapped_column(_jsonb_column(), nullable=True)
    last_processed_folder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # For source_type phone_file: the phone file id the row was registered for.
    source_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cellebrite_report_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cellebrite_file_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cellebrite_model_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    cellebrite_category: Mapped[str | None] = mapped_column(String(64), nullable=True)
    capture_time: Mapped[str | None] = mapped_column(String(64), nullable=True)
    creation_time: Mapped[str | None] = mapped_column(String(64), nullable=True)
    modify_time: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    has_geotag: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    # What the name claims and what the first bytes show (services/evidence_signature.py); null on a row not yet read.
    file_type_stated: Mapped[str | None] = mapped_column(String(32), nullable=True)
    file_type_detected: Mapped[str | None] = mapped_column(String(32), nullable=True)
    file_type_match: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Held from model reading until a person releases it: null, 'held' or 'released'. The release keeps who and when.
    reading_hold: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reading_hold_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    reading_hold_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    reading_released_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    reading_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # The malware scan (services/evidence_malware.py): null, 'waiting', 'clean', 'found' or 'failed'.
    malware_scan: Mapped[str | None] = mapped_column(String(16), nullable=True)
    malware_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tags: Mapped[list] = mapped_column(_jsonb_column(), server_default="[]", nullable=False)
    linked_entity_ids: Mapped[list] = mapped_column(_jsonb_column(), server_default="[]", nullable=False)
    metadata_: Mapped[dict] = mapped_column("metadata", _jsonb_column(), server_default="{}", nullable=False)

    # Relationships
    case = relationship("Case", foreign_keys=[case_id])
    folder = relationship(
        "EvidenceFolder",
        back_populates="files",
        foreign_keys=[folder_id],
    )
    last_processed_folder = relationship("EvidenceFolder", foreign_keys=[last_processed_folder_id])
    created_by = relationship("User", foreign_keys=[created_by_id])
    duplicate_of = relationship("EvidenceFile", remote_side=[id], foreign_keys=[duplicate_of_id])
    document_text = relationship(
        "EvidenceDocumentText",
        back_populates="evidence_file",
        cascade="all, delete-orphan",
        uselist=False,
        passive_deletes=True,
    )


class PendingChunkVector(Base):
    """A document chunk waiting for its vector. Owned by the evidence engine (app/services/pending_chunks.py); read
    here to say which files are not yet fully searchable."""

    __tablename__ = "pending_chunk_vectors"
    __table_args__ = (
        Index("ix_pending_chunk_vectors_document", "document_id", "revision_id"),
        Index("ix_pending_chunk_vectors_file", "evidence_file_id"),
        Index("ix_pending_chunk_vectors_state", "publication_state", "created_at"),
    )

    chunk_id: Mapped[str] = mapped_column(Text, primary_key=True)
    case_id: Mapped[str] = mapped_column(Text, nullable=False)
    document_id: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=True)
    revision_id: Mapped[str] = mapped_column(Text, nullable=False)
    job_id: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_metadata: Mapped[dict] = mapped_column(_jsonb_column(), nullable=False)
    publication_state: Mapped[str] = mapped_column(String(16), server_default="draft", nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EvidenceDocumentText(Base):
    __tablename__ = "evidence_document_texts"

    evidence_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_files.id", ondelete="CASCADE"),
        primary_key=True,
    )
    engine_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    character_count: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_locations: Mapped[list] = mapped_column(
        _jsonb_column(),
        server_default="[]",
        nullable=False,
    )
    processing_manifest: Mapped[dict | None] = mapped_column(_jsonb_column(), nullable=True)
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    evidence_file = relationship("EvidenceFile", back_populates="document_text")


class EvidenceTableGeometry(Base):
    """One page's worth of extracted table geometry for one evidence file.

    ``payload`` is the list of geometry-bearing ``per_table`` entries (see
    ``services/financial/pdf_tables.py`` ``ExtractedTable.to_json``) whose
    table rectangle landed on this page.  Bounded per page deliberately: the
    read path always knows which page it is asking about, and a year of a
    busy account never becomes one unbounded JSONB value.
    """

    __tablename__ = "evidence_table_geometry"
    __table_args__ = (
        CheckConstraint("page_number >= 1", name="ck_evidence_table_geometry_page"),
    )

    evidence_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_files.id", ondelete="CASCADE"),
        primary_key=True,
    )
    page_number: Mapped[int] = mapped_column(Integer, primary_key=True)
    engine_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    payload: Mapped[list] = mapped_column(
        _jsonb_column(),
        server_default="[]",
        nullable=False,
    )
    extracted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class EvidenceClaim(Base):
    __tablename__ = "evidence_claims"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evidence_file_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_files.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    revision_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    engine_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    claim_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(255), nullable=False)
    predicate: Mapped[str] = mapped_column(String(255), nullable=False)
    object_value: Mapped[dict] = mapped_column(_jsonb_column(), nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    source_location: Mapped[dict] = mapped_column(_jsonb_column(), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="grounded")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class IngestionLog(Base):
    __tablename__ = "ingestion_logs"
    __table_args__ = (
        Index("ix_ingestion_logs_case_id", "case_id"),
        Index("ix_ingestion_logs_case_created", "case_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    case_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cases.id", ondelete="CASCADE"),
        nullable=False,
    )

    evidence_file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("evidence_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,  # deleting a file looks up its log rows (20261109_evidence_delete_fk_indexes)
    )

    level: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str | None] = mapped_column(String(512), nullable=True)
    extra: Mapped[dict] = mapped_column(_jsonb_column(), server_default="{}", nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    # Relationships
    case = relationship("Case", foreign_keys=[case_id])
    evidence_file = relationship("EvidenceFile", foreign_keys=[evidence_file_id])


# The trigger's key (services.financial.audit_chain.lock_case_audit_chain takes the same one; a test keeps them equal).
CASE_AUDIT_LOCK_SQL = text("SELECT pg_advisory_xact_lock(hashtextextended('loupe.financial.audit:' || CAST(:case_id AS text), 0))")


def _audit_cases_in_flush(session) -> list:
    """Cases whose evidence_files rows this flush inserts, changes or deletes (each fires the audit trigger)."""
    cases = set()
    for obj in session.new:
        if isinstance(obj, EvidenceFile) and obj.case_id is not None:
            cases.add(obj.case_id)
    for obj in session.deleted:
        if isinstance(obj, EvidenceFile) and obj.case_id is not None:
            cases.add(obj.case_id)
    for obj in session.dirty:
        if isinstance(obj, EvidenceFile) and obj.case_id is not None and session.is_modified(obj):
            cases.add(obj.case_id)
    return sorted(cases, key=str)


@event.listens_for(Session, "before_flush")
def _lock_case_audit_before_evidence_writes(session, flush_context, instances):
    """Take the case audit lock before the flush locks any evidence_files row.

    The audit trigger on evidence_files takes this transaction-scoped lock after the UPDATE has locked the row.
    Writers that hold the lock and then lock file rows (sending files for processing) waited for such a row while
    its writer waited for the lock: Postgres ended one with 'deadlock detected' (19 Dec, Process pressed seconds
    after an upload). Taken here first, every ORM write to a file has one order: audit lock, then row.
    """
    cases = _audit_cases_in_flush(session)
    if not cases or session.get_bind().dialect.name != "postgresql":
        return
    for case_id in cases:
        session.execute(CASE_AUDIT_LOCK_SQL, dict(case_id=str(case_id)))
