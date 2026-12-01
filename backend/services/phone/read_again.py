"""Read a phone report again with the current reader (lx-phonecheck, 1 Dec 2026).

A reading that stopped part way through its report (``captured_incomplete``) and was made by an earlier reader can
be read again. The evidence engine makes a second reading of the same stored report beside the first
(``runner.run_capture(reads_again=...)``); it stays ``pending`` until it is ready. Then ``retire_earlier`` records
the replacement in the case decision ledger, marks the earlier reading superseded and makes the new one the reading
the case stands on, in one transaction. The earlier reading and every row of it are kept, never deleted.

A person's decision recorded against the earlier reading would not reach the new one, except the phone's name
(``readings.phone_labels`` gives every reading of one report the same name). So a reading that holds any other
such decision is not read again, and the screen says which decisions and how many: nothing a person decided is
lost by a re-read. Carrying them over is the next step if a phone ever needs it.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import text

from services.financial.decisions import Actor

# The engine's ``capture.CAPTURE_CODE_VERSION``; tests/test_phone_read_again.py keeps the two equal.
CURRENT_READER = "phone-capture-2"
CAPTURED = ("captured", "captured_incomplete")
SYSTEM_ACTOR = Actor(name="system: phone reader re-read", email="phone-reread@system.local")
REQUEST_NAMESPACE = uuid.UUID("6d1c2f9e-3a52-4c1b-9a8e-0f4b7d2c5e11")

NOT_FOUND = "Phone report not found"
NOT_PARTLY_READ = "Only a report that was read part way can be read again."
NOT_ACTIVE = "Only the reading the case stands on can be read again."
SAME_READER = "This report was already read with the current reader. Reading it again would give the same result."
ALREADY = "This report is already being read again."

# person decisions on a reading that a new reading would not carry: (plain words, SQL counting them)
_NOT_CARRIED = (
    ("phone settings and decisions", "SELECT count(*) FROM adjudications WHERE subject_type = 'phone_extraction' AND "
     "subject_id = CAST(:e AS uuid) AND decision NOT IN ('set_phone_label', 'supersede_phone_extraction')"),
    ("decisions on single records", "SELECT count(*) FROM adjudications a JOIN phone_record_subjects s ON s.id = "
     "a.subject_id WHERE a.subject_type = 'phone_record' AND s.extraction_id = CAST(:e AS uuid)"),
    ("corrected values", "SELECT count(*) FROM phone_value_corrections WHERE extraction_id = CAST(:e AS uuid)"),
    ("transcripts or picture texts a person corrected or confirmed", "SELECT count(*) FROM adjudications a JOIN "
     "phone_derived_texts d ON d.id = a.subject_id WHERE a.subject_type = 'phone_derived_text' AND d.extraction_id = "
     "CAST(:e AS uuid)"),
    ("translations a person corrected or confirmed", "SELECT count(*) FROM adjudications a JOIN phone_translations t "
     "ON t.id = a.subject_id WHERE a.subject_type = 'phone_translation' AND t.extraction_id = CAST(:e AS uuid)"),
)


def decisions_not_carried(conn, extraction_id) -> dict:
    """``{plain words: count}`` of the person decisions on this reading that a new reading would not carry."""
    out = {}
    for words, sql in _NOT_CARRIED:
        n = int(conn.execute(text(sql), {"e": str(extraction_id)}).scalar() or 0)
        if n:
            out[words] = n
    return out


def _row(conn, extraction_id):
    return conn.execute(text(
        "SELECT e.id, e.case_id, e.standing::text AS standing, e.capture_state::text AS capture_state, "
        "e.capture_code_version, e.record_count, e.first_container_id, c.stored_path, c.original_name, "
        "c.evidence_file_id, c.upload_sha256, l.root_path FROM phone_extractions e "
        "JOIN phone_extraction_containers c ON c.id = e.first_container_id "
        "LEFT JOIN phone_extraction_container_links l ON l.extraction_id = e.id AND l.container_id = c.id "
        "WHERE e.id = CAST(:e AS uuid)"), {"e": str(extraction_id)}).mappings().first()


def _in_progress(conn, extraction_id) -> bool:
    return bool(conn.execute(text(
        "SELECT 1 FROM phone_extractions WHERE flags->'reads_again'->>'extraction_id' = :e AND standing = 'pending' "
        "LIMIT 1"), {"e": str(extraction_id)}).first())


def check(conn, extraction_id) -> dict:
    """Whether this reading can be read again: ``{"can": bool, "why": words or None, "not_carried": {...}}``."""
    row = _row(conn, extraction_id)
    if row is None:
        return {"can": False, "why": NOT_FOUND, "not_carried": {}}
    why = None
    if row["capture_state"] != "captured_incomplete":
        why = NOT_PARTLY_READ
    elif row["standing"] != "active":
        why = NOT_ACTIVE
    elif row["capture_code_version"] == CURRENT_READER:
        why = SAME_READER
    elif _in_progress(conn, extraction_id):
        why = ALREADY
    blocking = decisions_not_carried(conn, extraction_id)
    if why is None and blocking:
        why = ("This phone holds decisions a new reading would not carry over yet: %s. It has not been read again, "
               "so nothing is lost." % "; ".join("%s %s" % (format(n, ","), w) for w, n in blocking.items()))
    return {"can": why is None, "why": why, "not_carried": blocking}


def job_request(conn, extraction_id, user_id=None) -> dict:
    """The engine job request for a re-read, for ``evidence_engine_client.create_phone_capture_job``. The request id
    is fixed per reading and reader, so pressing twice asks once."""
    row = _row(conn, extraction_id)
    return {
        "request_id": str(uuid.uuid5(REQUEST_NAMESPACE, "%s:%s" % (row["id"], CURRENT_READER))),
        "container_path": row["stored_path"], "root_path": row["root_path"] or "",
        "container_evidence_id": str(row["evidence_file_id"]), "original_name": row["original_name"],
        "upload_sha256": row["upload_sha256"], "requested_by_user_id": str(user_id) if user_id else None,
        "reads_again_extraction_id": str(row["id"]),
    }


def _reason(conn, prev, new) -> str:
    src = conn.execute(text("SELECT flags->'incomplete_source' FROM phone_extractions WHERE id = :e"),
                       {"e": str(prev.id)}).scalar() or {}
    where = (" The earlier reading stopped at line %s of the report." % format(src["line"], ",")) \
        if src.get("line") else ""
    return ("Read again with the current reader.%s The earlier reading is kept. Records: %s in the earlier reading, "
            "%s in this one." % (where, format(prev.record_count or 0, ","), format(new.record_count or 0, ",")))


def retire_earlier(session) -> list:
    """For each re-read that is ready, retire the earlier reading and make the new one current. Returns what was done
    per new reading. A re-read whose earlier reading gained a decision meanwhile stays pending, with the words why."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from postgres.models.phone_extraction import PhoneExtraction
    from services import activity_trail
    from services.financial import decisions

    ready = session.execute(text(
        "SELECT id FROM phone_extractions WHERE flags ? 'reads_again' AND standing = 'pending' AND capture_state IN "
        "('captured', 'captured_incomplete') ORDER BY created_at")).scalars().all()
    done = []
    for new_id in ready:
        new = session.get(PhoneExtraction, new_id, with_for_update=True)
        if new is None or new.standing != "pending":
            session.rollback()
            continue
        meta = (new.flags or {}).get("reads_again") or {}
        prev = session.get(PhoneExtraction, uuid.UUID(meta["extraction_id"]), with_for_update=True)
        conn = session.connection()
        held = None
        if prev is None or prev.standing != "active":
            held = "The earlier reading is no longer the one the case stands on, so it was not replaced."
        else:
            blocking = decisions_not_carried(conn, prev.id)
            if blocking:
                held = ("The earlier reading gained decisions a new reading would not carry over: %s. Both readings "
                        "are kept; the earlier one stays current." % "; ".join(
                            "%s %s" % (format(n, ","), w) for w, n in blocking.items()))
        if held:
            if meta.get("held") != held:
                new.flags = {**(new.flags or {}), "reads_again": {**meta, "held": held}}
                session.commit()
            else:
                session.rollback()
            done.append({"extraction_id": str(new_id), "held": held})
            continue
        actor = SYSTEM_ACTOR
        user = None
        if meta.get("requested_by_user_id"):
            from postgres.models.user import User
            from services.financial.quarantine_row import actor_from_user
            user = session.get(User, uuid.UUID(meta["requested_by_user_id"]))
            if user is not None:
                actor = actor_from_user(user)
        reason = _reason(conn, prev, new)
        decisions.record(session, case_id=prev.case_id, subject=prev,
                         subject_type=AdjudicationSubject.phone_extraction,
                         decision=AdjudicationDecision.supersede_phone_extraction, reason=reason, actor=actor,
                         before={"standing": "active", "replaced_by": None},
                         after={"standing": "superseded", "replaced_by": str(new.id)}, reason_kind="standard")
        prev.standing = "superseded"
        prev.superseded_at = datetime.now(timezone.utc)
        prev.superseded_by_user_id = actor.user_id
        prev.superseded_reason = reason
        new.supersedes_id = prev.id
        new.standing = "active"
        if user is not None:
            activity_trail.record("phone_extraction_superseded", db=session, user=user, case_id=prev.case_id,
                                  details={"replaced": str(prev.id), "by": str(new.id), "read_again": True})
        session.commit()
        done.append({"extraction_id": str(new_id), "replaced": str(prev.id)})
    return done
