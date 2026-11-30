"""Every voice note and video transcribed, and every text not in English translated, by themselves (lx-mediaauto).

Neil, 29 to 30 Nov 2026: "voice notes and foreign language absolutely should be done"; "go".

Transcription. Each case gets one automatic batch (``phone_derive_batches`` with ``scope = {"automatic": true}``)
and its audio and video files are queued into it a chunk at a time, only while fewer than ``LOW_WATER`` automatic
readings wait, so a case placed earlier in the order (a new phone in the newest case) is reached within one chunk
rather than behind a whole case. A file is queued once: a file with any transcript row (done, failed, waiting or a
person's) is never queued again by this pass. A person's cancel of the automatic batch stops the pass for that case.

Order (``case_order``): the measured backlog (30 Nov: about 55,000 files with a sound track, about 745 hours of
audio, about 450 hours of server time with Whisper base) is far over 24 hours, so the synthetic and automated-check
cases come first, then the newest real case, then every other case oldest first.

Cost to the live app: the work runs on the reading thread of the phone worker process, at nice 19 and idle I/O
class (``sweep_worker``), one model child at a time with two threads, and nothing is drawn while a release holds
(``embed_all.runner.release_held``). ``LOUPE_MEDIA_AUTO=0`` turns the automatic pass off; a person's requests and
batches still run.
"""
from __future__ import annotations

import logging
import os
import time
import uuid

from sqlalchemy import text

log = logging.getLogger(__name__)

SWITCH = "LOUPE_MEDIA_AUTO"
CHUNK = 200
LOW_WATER = 50
STEP_SECONDS = 60
SCOPE_WORDS = "Every voice note and video in this case, transcribed by itself"
CHECK_MARKS = ("(synthetic)", "(automated checks)")
REFERENCE_PREFIX = "Phone reference"
READABLE = ("f.category IN ('Audio', 'Video') AND f.disk_relpath IS NOT NULL AND coalesce(f.verification, '') NOT IN "
            "('missing', 'empty_placeholder')")

_last = {"at": 0.0}


def enabled() -> bool:
    return os.environ.get(SWITCH, "1") != "0"


def held() -> bool:
    from services.embed_all.runner import release_held
    return release_held()


def is_check_case(title) -> bool:
    return any(m in (title or "") for m in CHECK_MARKS)


def case_order(conn) -> list:
    """Case ids holding phones in the order their media is read: synthetic and automated-check cases, then the
    newest real case, then the rest oldest first. The phone reference cases are check data, never "the newest
    real case"."""
    rows = conn.execute(text(
        "SELECT c.id::text AS id, c.title FROM cases c WHERE c.deleted_at IS NULL AND EXISTS (SELECT 1 FROM "
        "phone_extractions e WHERE e.case_id = c.id) ORDER BY c.created_at, c.id")).fetchall()
    first = [r.id for r in rows if is_check_case(r.title)]
    real = [r.id for r in rows if not is_check_case(r.title) and not (r.title or "").startswith(REFERENCE_PREFIX)]
    first += real[-1:]
    return first + [r.id for r in rows if r.id not in first]


def _auto_batch(conn, case_id):
    return conn.execute(text(
        "SELECT id, cancelled_at FROM phone_derive_batches WHERE case_id = :c AND kind = 'transcript' AND "
        "scope ->> 'automatic' = 'true' ORDER BY created_at LIMIT 1"), {"c": case_id}).first()


def _waiting(conn) -> int:
    return int(conn.execute(text(
        "SELECT count(*) FROM phone_derived_texts d JOIN phone_derive_batches b ON b.id = d.batch_id WHERE "
        "b.scope ->> 'automatic' = 'true' AND d.state IN ('queued', 'running')")).scalar() or 0)


def enqueue_case(conn, case_id, limit=CHUNK) -> int:
    """Queue up to ``limit`` of the case's audio and video files that have no transcript row yet, voice notes
    (Audio) before videos, in the order of the report. Returns the number queued."""
    b = _auto_batch(conn, case_id)
    if b is not None and b.cancelled_at is not None:
        return 0
    if b is None:
        if not conn.execute(text("SELECT 1 FROM pv_file f WHERE f.case_id = :c AND " + READABLE + " AND NOT EXISTS "
                                 "(SELECT 1 FROM phone_derived_texts d WHERE d.case_id = :c AND d.file_uid = "
                                 "f.file_uid AND d.kind = 'transcript') LIMIT 1"), {"c": case_id}).first():
            return 0
        bid = uuid.uuid4()
        conn.execute(text(
            "INSERT INTO phone_derive_batches (id, case_id, kind, scope, scope_words, total, left_out) VALUES "
            "(:b, :c, 'transcript', CAST('{\"automatic\": true}' AS jsonb), :w, 0, CAST('{}' AS jsonb))"),
            {"b": bid, "c": case_id, "w": SCOPE_WORDS})
    else:
        bid = b.id
    # the inner query fixes the order; clock_timestamp() in the outer one then gives each row a later created_at,
    # which is the order readings are drawn in
    n = conn.execute(text(
        "INSERT INTO phone_derived_texts (id, case_id, extraction_id, file_uid, kind, batch_id, created_at) "
        "SELECT gen_random_uuid(), :c, s.extraction_id, s.file_uid, 'transcript', :b, clock_timestamp() FROM ("
        "SELECT f.extraction_id, f.file_uid FROM pv_file f WHERE f.case_id = :c AND " + READABLE + " AND NOT EXISTS "
        "(SELECT 1 FROM phone_derived_texts d WHERE d.case_id = :c AND d.file_uid = f.file_uid AND d.kind = "
        "'transcript') ORDER BY f.category = 'Video', f.ordinal NULLS LAST, f.file_uid LIMIT :n) s "
        "ON CONFLICT (case_id, file_uid, kind) WHERE state IN ('queued', 'running') DO NOTHING"),
        {"c": case_id, "b": bid, "n": limit}).rowcount
    if n:
        conn.execute(text("UPDATE phone_derive_batches SET total = total + :n WHERE id = :b"), {"n": n, "b": bid})
    return n


def enqueue_step(engine, force=False) -> int:
    """At most once a minute: when few automatic readings wait, queue the next chunk from the first case in the
    order that still has unread media. Returns the number queued."""
    now = time.monotonic()
    if not force and now - _last["at"] < STEP_SECONDS:
        return 0
    _last["at"] = now
    if not enabled() or held():
        return 0
    with engine.begin() as c:
        if _waiting(c) >= LOW_WATER:
            return 0
        for case_id in case_order(c):
            n = enqueue_case(c, case_id)
            if n:
                log.info("automatic transcription: queued %d files of case %s", n, case_id)
                return n
    return 0


# ---- progress, for the Setup screen ------------------------------------------------------------------------------

def transcription_progress(conn, case_id) -> dict:
    """True counts for one case: audio and video files that can be read, transcribed, with no sound track, that
    could not be read, waiting; the box's pace over the last hour; and the time left for this case at that pace."""
    r = conn.execute(text(
        "WITH d AS (SELECT file_uid, bool_or(state = 'done') AS done, bool_or(state IN ('queued', 'running')) AS "
        "waiting, bool_or(state = 'failed' AND coalesce(parameters ->> 'no_sound_track', '') = 'true') AS no_sound "
        "FROM phone_derived_texts WHERE case_id = :c AND kind = 'transcript' GROUP BY file_uid) "
        "SELECT count(*) AS files, count(*) FILTER (WHERE d.done) AS done, "
        "count(*) FILTER (WHERE NOT d.done AND d.waiting) AS waiting, "
        "count(*) FILTER (WHERE NOT d.done AND NOT d.waiting AND d.no_sound) AS no_sound, "
        "count(*) FILTER (WHERE NOT d.done AND NOT d.waiting AND NOT d.no_sound) AS failed "
        "FROM pv_file f LEFT JOIN d ON d.file_uid = f.file_uid WHERE f.case_id = :c AND " + READABLE),
        {"c": str(case_id)}).one()
    files, done, waiting = int(r.files), int(r.done), int(r.waiting)
    no_sound, failed = int(r.no_sound), int(r.failed)
    per_hour = int(conn.execute(text(
        "SELECT count(*) FROM phone_derived_texts WHERE kind = 'transcript' AND state IN ('done', 'failed') AND "
        "finished_at > now() - interval '1 hour'")).scalar() or 0)
    left = max(0, files - done - no_sound - failed)
    b = _auto_batch(conn, str(case_id))
    order = case_order(conn)
    return {"files": files, "done": done, "no_sound_track": no_sound, "failed": failed, "waiting": waiting,
            "left": left, "per_hour": per_hour,
            "hours_left": round(left / per_hour, 1) if per_hour and left else (0 if not left else None),
            "automatic": enabled(), "stopped_by_person": bool(b is not None and b.cancelled_at is not None),
            "position": (order.index(str(case_id)) + 1) if str(case_id) in order else None,
            "cases_in_order": len(order)}
