"""Stored mentions checked again after the checks change (followups, 4 Dec 2026).

A mention's list row shows the checks stored when it was last checked (``row.result``); only its detail works them out
afresh. So a change to the checks reached a stored mention only when its phone was read again: on 4 Dec every one
of the 1,824 stored mentions on live still said "22 Mar 2024" after the checks moved to en-US dates (decision D-6).
``checks.VERSION`` names the checks' code; the sweep's after-pass thread checks again, through the same
``service._check_row`` a read again uses, every mention stored with another version.

One mention a transaction, its row locked while it is checked (a mention a person is changing is skipped and taken
on the next pass), so a person's correction is never written over with a check of the words before it. A check
changes only the outcome, the stored checks and when they ran; a person's decision and correction stay. Measured on
live 4 Dec, read-only: 1,824 mentions on 6 cases checked again in 108 s, no outcome changed.
"""
from __future__ import annotations

import logging

from sqlalchemy import select, text
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)
EVERY_SECONDS = 600
BATCH = 200


def stale_ids(conn, limit=BATCH) -> list:
    """(case, mention) of the mentions whose stored checks were made by another version of the checks, oldest check
    first."""
    from services.mentions import checks as C
    return [(str(r[0]), r[1]) for r in conn.execute(text(
        "SELECT case_id, id FROM phone_mentions WHERE coalesce(result->>'checks_version', '') <> :v ORDER BY "
        "checked_at NULLS FIRST, id LIMIT :n"), {"v": C.VERSION, "n": limit})]


def recheck_stale(engine, limit=BATCH) -> int:
    """Checks again up to ``limit`` stale mentions, one case's data read once in one session; returns how many."""
    from postgres.models.phone_mention import PhoneMention
    from services.mentions import service as S
    from services.mentions.data import CaseData
    with engine.connect() as conn:
        found = stale_ids(conn, limit)
        conn.rollback()
    by_case: dict[str, list] = {}
    for case, mid in found:
        by_case.setdefault(case, []).append(mid)
    done = 0
    for case, ids in by_case.items():
        with Session(engine) as db:
            data = CaseData(db, case)
            for mid in ids:
                row = db.execute(select(PhoneMention).where(PhoneMention.id == mid)
                                 .with_for_update(skip_locked=True)).scalar_one_or_none()
                if row is None:
                    db.rollback()
                    continue
                S._check_row(data, row)
                db.commit()   # one mention a transaction: its lock is held only while it is checked
                done += 1
    return done


def _loop(engine, stop):
    while not stop.is_set():
        try:
            n = recheck_stale(engine)
            if n:
                log.info("mentions checked again after the checks changed: %d", n)
                continue   # more may be waiting
        except Exception:  # noqa: BLE001
            log.exception("mentions check-again step failed")
        stop.wait(EVERY_SECONDS)


_worker = {"thread": None}


def start_worker(engine):
    import threading
    t = _worker["thread"]
    if t is not None and t.is_alive():
        return
    from services.phone import sweep
    stop = sweep._STOP.get("event") or threading.Event()
    _worker["thread"] = threading.Thread(target=_loop, args=(engine, stop), name="mentions-check-again", daemon=True)
    _worker["thread"].start()


def install():
    """Called by the sweep worker."""
    from services.phone import sweep
    sweep.register_after_pass(start_worker)
