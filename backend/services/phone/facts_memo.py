"""Phone facts kept on disk, so the first open of a large phone's facts is a file read (followups m120321330022861).

On the largest live phone (967,543 records, 3 Dec 2026) the facts sections took 24 s (counts), 14 s (shape), 16 s
(people), 4 s (completeness) and 2 s (owner) to build cold, and the route kept them only in its own worker's memory,
so the first open after every restart, and the first open in the other worker, paid that again.

Each saved section carries the phone's change stamp (``profile.change_stamp``, which moves whenever any table the
sections read changes) with the zone its days are read in and a hash of the backend code. A section is
served from here only when both match, so a saved copy is never older than what a fresh build would show. The phone
sweep (its own process) builds the sections of every large phone on a thread of its own (``warm``); the facts route reads
and saves the same files, so both API workers share them.

PHONE_FACTS_MEMO_DIR names the folder (empty turns the disk copies off); PHONE_FACTS_WARM_MIN_RECORDS (default
100,000) is the smallest phone the sweep builds ahead: smaller phones build in well under a second.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
from pathlib import Path

from sqlalchemy import text

log = logging.getLogger(__name__)

WARM_EVERY_SECONDS = 120  # the stamps of the large phones cost 0.2 to 0.9 s each (phone files count), 3 Dec
_last_warm = {"at": 0.0}


def _code_hash():
    """sha256 over the backend's services, routers and postgres Python files, taken when this module loads."""
    root = Path(__file__).resolve().parents[2]
    digest = hashlib.sha256()
    try:
        files = []
        for part in ("services", "routers", "postgres"):
            for folder, folders, names in os.walk(root / part):
                folders[:] = [f for f in folders if not f.startswith(".") and f not in ("__pycache__", "tests")]
                files.extend(Path(folder) / n for n in names if n.endswith(".py"))
        for path in sorted(files, key=lambda p: p.relative_to(root).as_posix()):
            digest.update(path.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(path.read_bytes()).digest())
        return digest.hexdigest()[:32]
    except OSError:
        log.warning("phone facts code hash unavailable; facts are not kept on disk", exc_info=True)
        return None


CODE = _code_hash()


def memo_dir():
    configured = os.environ.get("PHONE_FACTS_MEMO_DIR")
    if configured is not None:
        return Path(configured) if configured else None
    return Path.home() / ".cache" / "loupe-phone-facts"


def _path(case_id, extraction_id, section):
    d = memo_dir()
    if d is None or CODE is None:
        return None
    return d / str(case_id) / ("%s-%s.json" % (extraction_id, section))


def load(case_id, extraction_id, section, stamp):
    """The saved section for this stamp and code, or None."""
    path = _path(case_id, extraction_id, section)
    if path is None:
        return None
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if saved.get("code") != CODE or saved.get("stamp") != stamp:
        return None
    return saved.get("body")


def save(case_id, extraction_id, section, stamp, body) -> bool:
    path = _path(case_id, extraction_id, section)
    if path is None:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".facts-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({"code": CODE, "stamp": stamp, "body": body}, f, default=str)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return True
    except OSError:
        log.warning("phone facts not saved to disk: %s", path, exc_info=True)
        return False


def stamp(conn, case_id, extraction_id) -> str:
    """The phone's change stamp with the zone its days are read in (the case's, or the asker's own view zone): the
    sections are the same for the same value. Raises ``profile.NotFound`` for a phone not in the case."""
    from services.phone import profile, streams
    return "%s|%s" % (profile.change_stamp(conn, case_id, extraction_id), streams.case_zone(conn, case_id)["name"])


def build(conn, case_id, extraction_id, section, stamp=None):
    """The section as the route serves it: the saved copy when current, else built and saved. Returns the body."""
    from services.phone import facts
    if stamp is None:
        stamp = globals()["stamp"](conn, case_id, extraction_id)
    body = load(case_id, extraction_id, section, stamp)
    if body is None:
        body = facts.section(conn, case_id, extraction_id, section)
        save(case_id, extraction_id, section, stamp, body)
    return body


def large_phones(conn, min_records):
    from postgres.soft_delete import live_case_sql
    return [tuple(r) for r in conn.execute(text(
        "SELECT e.case_id, e.id FROM phone_extractions e WHERE e.record_count >= :n AND " + live_case_sql("e.case_id")
        + " ORDER BY e.record_count DESC"), {"n": min_records})]


def warm(engine, now=None) -> dict:
    """After a sweep pass: build every section of each large phone whose saved copy is missing or out of date, at
    most every WARM_EVERY_SECONDS. Read-only; a phone that fails is logged and the others go on."""
    now = time.monotonic() if now is None else now
    if memo_dir() is None or CODE is None or now - _last_warm["at"] < WARM_EVERY_SECONDS:
        return {}
    _last_warm["at"] = now
    from services.phone import facts
    from services.phone import profile
    min_records = int(os.environ.get("PHONE_FACTS_WARM_MIN_RECORDS", "100000"))
    built = {}
    with engine.connect() as conn:
        phones = large_phones(conn, min_records)
        conn.rollback()
    for case_id, ext in phones:
        try:
            with engine.connect() as conn:
                # one snapshot: the stamp and the sections read the same rows
                conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
                now_stamp = stamp(conn, case_id, ext)
                for section in facts.SECTIONS:
                    if load(case_id, ext, section, now_stamp) is None:
                        save(case_id, ext, section, now_stamp, facts.section(conn, case_id, ext, section))
                        built.setdefault(str(ext), []).append(section)
                conn.rollback()
        except (facts.NotFound, profile.NotFound):
            continue
        except Exception:  # noqa: BLE001
            log.exception("phone facts for %s not built ahead", ext)
    if built:
        log.info("phone facts built ahead: %s", built)
    return built


_worker = {"thread": None}


def _warm_loop(engine, stop):
    while not stop.is_set():
        try:
            warm(engine)
        except Exception:  # noqa: BLE001
            log.exception("phone facts warm step failed")
        stop.wait(WARM_EVERY_SECONDS)


def start_worker(engine):
    """The sweep's after-pass hook: starts, once per process, the thread that builds facts ahead. On its own thread,
    so reading phones never waits for it (after a release it builds every large phone again: 6 phones in 292 s, 3 Dec
    2026, read-only)."""
    import threading
    t = _worker["thread"]
    if t is not None and t.is_alive():
        return
    from services.phone import sweep
    stop = sweep._STOP.get("event") or threading.Event()
    _worker["thread"] = threading.Thread(target=_warm_loop, args=(engine, stop), name="phone-facts-ahead", daemon=True)
    _worker["thread"].start()


def install():
    """Called by the sweep worker."""
    from services.phone import sweep
    sweep.register_after_pass(start_worker)
