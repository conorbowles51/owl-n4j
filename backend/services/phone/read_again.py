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


def _reason(conn, prev, new, carried=None) -> str:
    src = conn.execute(text("SELECT flags->'incomplete_source' FROM phone_extractions WHERE id = :e"),
                       {"e": str(prev.id)}).scalar() or {}
    where = (" The earlier reading stopped at line %s of the report." % format(src["line"], ",")) \
        if src.get("line") else ""
    c = carried or {}
    kept = ""
    if c.get("machine_texts") or c.get("translations"):
        kept = (" Carried to this reading unchanged: %s machine transcripts or picture texts and %s translations."
                % (format(c.get("machine_texts", 0), ","), format(c.get("translations", 0), ",")))
    return ("Read again with the current reader.%s The earlier reading is kept. Records: %s in the earlier reading, "
            "%s in this one.%s" % (where, format(prev.record_count or 0, ","), format(new.record_count or 0, ","),
                                   kept))


def interpreted(conn, extraction_id) -> bool:
    """The new reading has been interpreted under the current rules, so it shows whole the moment it is current. The
    sweep interprets a pending reading too (``sweep.candidates``); until then the earlier reading stays current, so
    the phone never shows without its conversations, and the automatic transcription pass (which reads only the
    current reading's files) is not offered the new reading's voice notes before their transcripts are carried."""
    from services.phone import sweep
    state = conn.execute(text("SELECT status FROM phone_interpretation_state WHERE extraction_id = CAST(:e AS uuid)"),
                         {"e": str(extraction_id)}).scalar()
    return state is not None and state != "failed" and not sweep.candidates(conn, limit=None, only=extraction_id)


# Machine texts of the earlier reading made by Loupe's own models without a person's correction or confirmation
# (a reading holding a person's is not read again: ``decisions_not_carried``). The new reading of the same report
# holds the same files and messages at the same places, under new ids (``ids.record_uid`` and ``ids.file_uid`` are
# of the reading, the document and the position). A transcript or picture text is carried to the new reading's file
# at the same position when the file's bytes are the same (SHA-256 of the file on disk); a translation to the message
# at the same position when its text is the same (SHA-256 of the text), and to a carried machine text. Each copy keeps
# the model, the time it was made and its text, and names the row it was carried from (``parameters.carried_from``).
# Without this the two real phones re-read on 2 Dec 2026 would have lost 201 transcripts (about 42 hours of the
# automatic pass) and 1,227 translations from their screens until the pass came round again.
_DERIVED_COLS = ("case_id", "kind", "state", "text", "text_folded", "model", "model_version", "segments", "error",
                 "attempts", "created_by_user_id", "created_at", "started_at", "finished_at", "model_id",
                 "weights_sha256", "input_sha256", "provider", "sniffed_container", "language", "duration_seconds",
                 "asked_by_person", "solo")
_TRANSLATION_COLS = ("case_id", "source_type", "state", "outcome", "source_sha256", "source_chars",
                     "detected_language", "detected_language_name", "detected_confidence", "detector",
                     "detector_version", "target_language", "text", "text_folded", "segments", "model", "model_id",
                     "model_version", "weights_sha256", "provider", "error", "attempts", "solo", "created_by_user_id",
                     "created_at", "started_at", "finished_at", "language_given", "decided_over", "automatic")


def carry_machine_texts(conn, prev_id, new_id) -> dict:
    """Copy the earlier reading's finished machine texts and translations to the new reading (see above). Returns
    counts: carried, and left behind because the file or the text differs."""
    import json

    from services.phone import ids
    from services.phone.translate import sha256_text
    p = {"p": str(prev_id), "n": str(new_id)}
    derived = conn.execute(text(
        "SELECT d.id AS old_id, nf.file_uid AS new_file FROM phone_derived_texts d "
        "JOIN phone_files of ON of.extraction_id = d.extraction_id AND of.file_uid = d.file_uid "
        "LEFT JOIN phone_files nf ON nf.extraction_id = CAST(:n AS uuid) AND nf.document_index = of.document_index "
        "AND nf.ordinal = of.ordinal AND nf.disk_sha256 = of.disk_sha256 AND nf.local_path IS NOT DISTINCT FROM "
        "of.local_path "
        "WHERE d.extraction_id = CAST(:p AS uuid) AND d.state = 'done' AND d.corrected_at IS NULL AND "
        "d.confirmed_at IS NULL AND of.disk_sha256 IS NOT NULL ORDER BY d.created_at, d.id"), p).fetchall()
    out = {"machine_texts": 0, "machine_texts_left": 0, "translations": 0, "translations_left": 0}
    new_derived = {}
    cols = ", ".join(_DERIVED_COLS)
    for r in derived:
        if r.new_file is None:
            out["machine_texts_left"] += 1
            continue
        nid = uuid.uuid4()
        conn.execute(text(
            "INSERT INTO phone_derived_texts (id, extraction_id, file_uid, parameters, %s) SELECT :nid, "
            "CAST(:n AS uuid), :f, coalesce(parameters, '{}'::jsonb) || CAST(:c AS jsonb), %s FROM phone_derived_texts "
            "WHERE id = :o" % (cols, cols)),
            {"nid": nid, "n": str(new_id), "f": r.new_file, "o": r.old_id,
             "c": json.dumps({"carried_from": {"derived_text_id": str(r.old_id), "extraction_id": str(prev_id)}})})
        new_derived[str(r.old_id)] = nid
        out["machine_texts"] += 1
    trans = conn.execute(text(
        "SELECT t.id, t.source_type, t.source_key, t.source_sha256, ev.document_index, ev.ordinal "
        "FROM phone_translations t LEFT JOIN phone_comm_events ev ON t.source_type = 'message' AND ev.event_uid = "
        "t.source_key AND ev.extraction_id = t.extraction_id "
        "WHERE t.extraction_id = CAST(:p AS uuid) AND t.state = 'done' AND t.corrected_at IS NULL AND "
        "t.confirmed_at IS NULL ORDER BY t.created_at, t.id"), p).fetchall()
    tcols = ", ".join(_TRANSLATION_COLS)
    seen = set()
    for t in trans:
        key = None
        if t.source_type == "derived_text":
            key = new_derived.get(str(t.source_key))
        elif t.ordinal is not None:
            cand = uuid.uuid5(ids.record_uid(new_id, t.document_index, t.ordinal), "comm")
            body = conn.execute(text(
                "SELECT ev.body FROM phone_comm_events ev JOIN phone_interpretation_state st ON st.extraction_id = "
                "ev.extraction_id AND st.generation = ev.generation WHERE ev.event_uid = :k AND ev.extraction_id = "
                "CAST(:n AS uuid)"), {"k": cand, "n": str(new_id)}).first()
            if body is not None and sha256_text(body.body or "") == t.source_sha256:
                key = cand
        if key is None or (t.source_type, str(key)) in seen:
            out["translations_left"] += 1
            continue
        seen.add((t.source_type, str(key)))
        conn.execute(text(
            "INSERT INTO phone_translations (id, extraction_id, source_key, parameters, %s) SELECT :nid, "
            "CAST(:n AS uuid), :k, coalesce(parameters, '{}'::jsonb) || CAST(:c AS jsonb), %s FROM phone_translations "
            "WHERE id = :o" % (tcols, tcols)),
            {"nid": uuid.uuid4(), "n": str(new_id), "k": key, "o": t.id,
             "c": json.dumps({"carried_from": {"translation_id": str(t.id), "extraction_id": str(prev_id)}})})
        out["translations"] += 1
    return out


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
        if not held and not interpreted(conn, new.id):
            session.rollback()  # waits for the sweep to interpret it; nothing to say yet
            continue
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
        carried = carry_machine_texts(conn, prev.id, new.id)
        reason = _reason(conn, prev, new, carried)
        decisions.record(session, case_id=prev.case_id, subject=prev,
                         subject_type=AdjudicationSubject.phone_extraction,
                         decision=AdjudicationDecision.supersede_phone_extraction, reason=reason, actor=actor,
                         before={"standing": "active", "replaced_by": None, "carried": None},
                         after={"standing": "superseded", "replaced_by": str(new.id), "carried": carried},
                         reason_kind="standard")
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
        done.append({"extraction_id": str(new_id), "replaced": str(prev.id), "carried": carried})
    return done
