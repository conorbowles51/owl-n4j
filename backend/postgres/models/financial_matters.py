"""Whose money a case is about (fraud plan U1): matters, Loupe's suggestions for them, and when they were last built.

A matter is one question of trusted money inside a case: whose money it was, who was trusted with it, who else
benefited, which accounts are whose, the kind of relationship and the authority a person entered from a document.
The row is only the matter's stable identity. Everything a person sets is an ``adjudications`` row on it (subject
``matter``, decision ``set_matter``) and the matter's state is the replay of those rows, so history is never
overwritten (services.financial.matters).

A suggestion is Loupe's reading of the statements (a payee who holds another produced account, a shared printed
address, a name on a credit line, a joint or client-money account). It is never a fact: it enters a matter only
when a person confirms it, and that confirmation is the matter decision. Suggestions are kept in their own table,
not in ``financial_judgements``, because every reader of that table (the judgement-call review, account badges, the
expert packet, the track record) lists its rows as calls about how a statement was read.
"""
import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from postgres.base import Base

# 'gone': a suggestion a rebuild no longer finds (its lines were corrected or removed). Kept, never deleted.
SUGGESTION_STATUSES = ('open', 'confirmed', 'rejected', 'gone')


def _json():
    return JSONB().with_variant(JSON(), 'sqlite')


class FinancialMatter(Base):
    __tablename__ = 'financial_matters'
    __table_args__ = (
        CheckConstraint("length(trim(title)) BETWEEN 1 AND 200", name='ck_financial_matters_title'),
        Index('ix_financial_matters_case', 'case_id'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('cases.id', ondelete='CASCADE'), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    created_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FinancialMatterSuggestion(Base):
    __tablename__ = 'financial_matter_suggestions'
    __table_args__ = (
        CheckConstraint(f"status IN {SUGGESTION_STATUSES}", name='ck_financial_matter_suggestions_status'),
        UniqueConstraint('case_id', 'rule_id', 'key', name='uq_financial_matter_suggestions_key'),
        Index('ix_financial_matter_suggestions_case', 'case_id', 'status'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('cases.id', ondelete='CASCADE'), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(48), nullable=False)
    # Stable identity of what was suggested (who, which accounts), so a rebuild finds the same row.
    key: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default='open')
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict] = mapped_column(_json(), nullable=False, default=dict)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    resolved_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolved_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    matter_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    adjudication_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class FinancialMatterBuild(Base):
    """When the case's suggestions were last built, and over which statements (a fingerprint of the ledger)."""
    __tablename__ = 'financial_matter_builds'

    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('cases.id', ondelete='CASCADE'), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(128), nullable=False)
    built_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    payments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Why a build read nothing or less than the whole case (too many payments, a ledger that cannot be captured).
    note: Mapped[str | None] = mapped_column(Text, nullable=True)


BRIEF_READING_STATUSES = ('read', 'failed')


class FinancialMatterBriefReading(Base):
    """A model's reading of one version of a matter's brief (fraud plan U1B). It is the model's work, never a person's:
    each item is a suggestion that counts only once a person confirms or changes it, and that decision is a matter
    decision in the case decision ledger (part ``brief_points``). The brief's words are copied here so the reading
    always shows exactly what was read."""
    __tablename__ = 'financial_matter_brief_readings'
    __table_args__ = (
        CheckConstraint(f"status IN {BRIEF_READING_STATUSES}", name='ck_financial_matter_brief_readings_status'),
        Index('ix_financial_matter_brief_readings_matter', 'matter_id', 'created_at'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('cases.id', ondelete='CASCADE'), nullable=False)
    matter_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('financial_matters.id', ondelete='CASCADE'),
                                                 nullable=False)
    brief_version: Mapped[int] = mapped_column(Integer, nullable=False)
    brief_text: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(48), nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # [{id, kind, quote, name, described_as, what, date_text, exact_date, amount_minor, currency, question, why}]
    items: Mapped[list] = mapped_column(_json(), nullable=False, default=list)
    # What the model returned that was left out, each with why (its words are not in the brief, an amount the brief
    # does not state): counted on screen, never dropped silently.
    left_out: Mapped[list] = mapped_column(_json(), nullable=False, default=list)
    usage: Mapped[dict | None] = mapped_column(_json(), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_by_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_by_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


LEAD_DECISIONS = ('explained', 'unexplained', 'needs_record', 'reopened')


class FinancialLeadDecision(Base):
    """A person's decision on payments listed by a lead of the Review step (fraud plan U2): explained (with its
    reason and, where it rests on one, the authority item), unexplained, or needs a record (which one). Rows are only
    ever added: a later decision on a payment replaces the earlier one on screen and both stay in the history.
    'reopened' puts the payments back on the open list. A decision is about payments, so it follows a corrected
    payment to its replacement and the lead then says its lines changed since the decision."""
    __tablename__ = 'financial_lead_decisions'
    __table_args__ = (
        CheckConstraint(f"decision IN {LEAD_DECISIONS}", name='ck_financial_lead_decisions_decision'),
        CheckConstraint("length(trim(reason)) BETWEEN 1 AND 4000", name='ck_financial_lead_decisions_reason'),
        Index('ix_financial_lead_decisions_matter', 'matter_id', 'recorded_at'),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('cases.id', ondelete='CASCADE'), nullable=False)
    matter_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey('financial_matters.id', ondelete='CASCADE'),
                                                 nullable=False)
    lead_id: Mapped[str] = mapped_column(String(64), nullable=False)
    check_key: Mapped[str] = mapped_column(String(48), nullable=False)
    transaction_ids: Mapped[list] = mapped_column(_json(), nullable=False, default=list)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    # 'typed' (the person's words) or 'proposal' (the person accepted Loupe's proposal, kept in ``basis``).
    reason_kind: Mapped[str] = mapped_column(String(16), nullable=False, default='typed')
    # {proposal, authority_id, authority_text, source} for an explanation; {record} for "needs a record".
    basis: Mapped[dict | None] = mapped_column(_json(), nullable=True)
    actor_name: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
