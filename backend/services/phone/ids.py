"""Stable identifiers for phone rows (02 section 1.2).

``record_uid`` and ``file_uid`` are uuid5 of 01's positional key under a fixed namespace. 01's ordinals are a
function of the report bytes, so the identifiers are the same on every re-run and resume. The engine writes
``file_uid`` on each ``phone_files`` row at capture (``evidence-engine/app/phone/ids.py`` holds the same namespace;
a test on each side pins it).
"""
from __future__ import annotations

import uuid

PHONE_NS = uuid.UUID("8fa2f9a7-e6b9-4809-a082-208cf14fa25c")


def record_uid(extraction_id, document_index: int, ordinal: int) -> uuid.UUID:
    return uuid.uuid5(PHONE_NS, f"{extraction_id}/{document_index}/r{ordinal}")


def file_uid(extraction_id, document_index: int, ordinal: int) -> uuid.UUID:
    return uuid.uuid5(PHONE_NS, f"{extraction_id}/{document_index}/f{ordinal}")


def phone_ids(values) -> list[str]:
    """The values that are phone ids (uuids), as text, for ``extraction_id = ANY(CAST(:p AS uuid[]))``.

    Comparing the column as text (``extraction_id::text = ANY(:p)``) lets no index serve the read, so each one reads
    the whole table (2.2 s for a phone's location count on the largest live phone, 3 ms with the cast, 3 Dec 2026).
    A value that is not a uuid never matched a phone; it is left out here rather than failing the cast."""
    out = []
    for v in values or []:
        try:
            out.append(str(uuid.UUID(str(v))))
        except (ValueError, TypeError, AttributeError):
            continue
    return out
