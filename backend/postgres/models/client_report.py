"""A client report: the case work a person chose to send to a client, in the order they chose (cf-casereport).

Holds only the choice: a title, the client's name, a marking and, per section, the items by type and id with who added
each and when. What each item says and where it comes from is read from the case when the report is printed, so a
correction made in the case reaches the report. Deleting a report keeps the row, marked deleted. See migration
20261213_client_reports.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from postgres.base import Base

JSON_DOCUMENT = JSONB().with_variant(JSON(), "sqlite")


class ClientReport(Base):
    __tablename__ = "client_reports"
    __table_args__ = (
        CheckConstraint("privilege_marking IN ('unmarked', 'confidential', 'privileged_confidential')",
                        name="ck_client_reports_marking"),
        Index("ix_client_reports_case", "case_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    case_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cases.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    client_name: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    privilege_marking: Mapped[str] = mapped_column(String(32), nullable=False, default="unmarked", server_default="unmarked")
    # [{"kind": "timeline", "items": [{"type", "id", "label", "added_by", "added_at"}]}, ...], in the chosen order.
    sections: Mapped[list] = mapped_column(JSON_DOCUMENT, nullable=False, default=list)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    updated_by_name: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
