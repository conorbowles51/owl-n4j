"""What a person said when adding a phone report (pd-list B): its name, whose phone it is, and whether to read people,
places and money in its messages once it is read.

The choices are stored on the uploaded Evidence file (``metadata.phone_intent``) the moment the person makes them, so
they can leave the page at once. Once the report's reading is in the case and interpreted, the phone sweep applies
them through the same paths a person uses on the phone's page: ``set_phone_label`` and ``set_phone_owner`` decisions
in the person's own name, with the reason saying they were given when the report was added. Reading the messages
starts only when its measured cost stays within the limits a person may start without a second look (COMMON rule 7:
at most $1 and 10 minutes); above them it waits for the person to start it from the phone, and the intent says so.

Each choice is applied once: the outcome of each is written back (``applied``), so a later pass never repeats it.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

log = logging.getLogger(__name__)

LABEL_LIMIT = 200
OWNER_LIMIT = 200
# COMMON rule 7: work above $1 or 10 minutes waits behind a button
AUTO_USD = 1.0
AUTO_SECONDS = 600
REASON = "Given by %s when the phone report was added."


class IntentError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _clean(value, limit, what):
    if value is None:
        return None
    value = " ".join(str(value).split())
    if not value:
        return None
    if len(value) > limit:
        raise IntentError("%s can be at most %d characters." % (what, limit))
    return value


def record(db: Session, *, case_id, evidence_file_id, user, label=None, owner_name=None, read_mentions=False) -> dict:
    """Store the person's choices on the uploaded file. Choices already applied are not changed."""
    from postgres.models.evidence import EvidenceFile
    f = db.get(EvidenceFile, uuid.UUID(str(evidence_file_id)))
    if f is None or str(f.case_id) != str(case_id) or getattr(f, "deleted_at", None) is not None:
        raise IntentError("That file is not in this case.", 404)
    meta = dict(f.metadata_ or {})
    old = meta.get("phone_intent") or {}
    if old.get("applied"):
        raise IntentError("These choices were already applied to the phone. Change them on the phone's own page.", 409)
    intent = {
        "label": _clean(label, LABEL_LIMIT, "A phone's name"),
        "owner_name": _clean(owner_name, OWNER_LIMIT, "An owner's name"),
        "read_mentions": bool(read_mentions),
        "user_id": str(user.id), "user_name": getattr(user, "name", None) or getattr(user, "email", None),
        "at": datetime.now(timezone.utc).isoformat(),
        "applied": None,
    }
    meta["phone_intent"] = intent
    f.metadata_ = meta
    flag_modified(f, "metadata_")
    db.commit()
    return public(intent)


def public(intent: dict | None) -> dict | None:
    """The intent as the screens show it (without the user id)."""
    if not intent:
        return None
    return {k: intent.get(k) for k in ("label", "owner_name", "read_mentions", "user_name", "at", "applied")}


def pending(conn) -> list:
    """Intents not applied yet whose report has been read and interpreted: (file id, case id, extraction id, intent)."""
    rows = conn.execute(text(
        "SELECT f.id AS file_id, f.case_id, e.id AS extraction_id, f.metadata -> 'phone_intent' AS intent "
        "FROM evidence_files f JOIN phone_extraction_containers c ON c.evidence_file_id = f.id "
        "JOIN phone_extractions e ON e.first_container_id = c.id "
        "JOIN phone_interpretation_state s ON s.extraction_id = e.id AND s.status = 'done' "
        "WHERE f.deleted_at IS NULL AND f.metadata ? 'phone_intent' "
        "AND COALESCE(jsonb_typeof(f.metadata -> 'phone_intent' -> 'applied'), 'null') = 'null' "
        "AND e.capture_state IN ('captured', 'captured_incomplete') AND e.standing IN ('active', 'pending')")).mappings().all()
    return [dict(r) for r in rows if r["extraction_id"] is not None]


def apply_one(db: Session, *, file_id, case_id, extraction_id, intent: dict, mentions_start=None, texts_count=None) -> dict:
    """Apply one stored intent through the person's own decision paths, and write back what happened to each choice."""
    from postgres.models.evidence import EvidenceFile
    from postgres.models.user import User
    from services.financial.quarantine_row import ActorError, actor_from_user
    from services.phone import corrections
    user = db.get(User, uuid.UUID(intent["user_id"])) if intent.get("user_id") else None
    applied: dict = {"at": datetime.now(timezone.utc).isoformat()}
    try:
        actor = actor_from_user(user) if user is not None else None
    except ActorError:
        actor = None
    reason = REASON % (intent.get("user_name") or "the person who added it")
    for key, fn, kwargs in (("label", corrections.set_label, {"label": intent.get("label")}),
                            ("owner_name", corrections.set_owner, {"owner_name": intent.get("owner_name")})):
        if not intent.get(key):
            continue
        if actor is None:
            applied[key] = "not applied: the person who gave it no longer has an account"
            continue
        try:
            fn(db, case_id=case_id, extraction_id=extraction_id, reason=reason, actor=actor, **kwargs)
            db.commit()
            applied[key] = "applied"
        except corrections.CorrectionError as exc:
            db.rollback()
            applied[key] = "not applied: %s" % exc
    if intent.get("read_mentions"):
        from services.mentions import messages as MS
        from services.mentions.model_reader import estimate
        n = texts_count if texts_count is not None else MS.count(db, str(case_id), str(extraction_id))
        est = estimate(n)
        applied["mentions_estimate"] = est
        if est["usd"] > AUTO_USD or est["seconds"] > AUTO_SECONDS:
            applied["mentions"] = "waiting"
        elif user is None:
            applied["mentions"] = "not started: the person who asked no longer has an account"
        else:
            try:
                (mentions_start or _start_mentions)(db, case_id, extraction_id, user)
                applied["mentions"] = "started"
            except Exception as exc:  # noqa: BLE001  the choice stays visible with why it did not start
                db.rollback()
                log.exception("mentions reading after add failed to start")
                applied["mentions"] = "not started: %s" % exc
    f = db.get(EvidenceFile, uuid.UUID(str(file_id)))
    meta = dict(f.metadata_ or {})
    meta["phone_intent"] = dict(meta.get("phone_intent") or intent, applied=applied)
    f.metadata_ = meta
    flag_modified(f, "metadata_")
    db.commit()
    return applied


def _start_mentions(db, case_id, extraction_id, user):
    from services.mentions import service
    service.start(db, case_id, extraction_id, user=user, reader="model")


def apply_pending(engine) -> int:
    """The phone sweep's after-pass step: apply every intent whose report is now read."""
    from sqlalchemy.orm import sessionmaker
    with engine.connect() as conn:
        rows = pending(conn)
    done = 0
    for r in rows:
        Session = sessionmaker(bind=engine)
        with Session() as db:
            try:
                apply_one(db, file_id=r["file_id"], case_id=r["case_id"], extraction_id=r["extraction_id"], intent=r["intent"])
                done += 1
            except Exception:  # noqa: BLE001  one bad intent never stops the others
                db.rollback()
                log.exception("applying a phone report's add choices failed for file %s", r["file_id"])
    return done


def install() -> None:
    """Called by the sweep worker."""
    from services.phone import sweep
    sweep.register_after_pass(apply_pending)


def intents_for(db: Session, file_ids) -> dict:
    """``{file id: public intent}`` for the given Evidence files."""
    from postgres.models.evidence import EvidenceFile
    ids = [uuid.UUID(str(i)) for i in file_ids]
    if not ids:
        return {}
    return {str(i): public((m or {}).get("phone_intent")) for i, m in
            db.execute(select(EvidenceFile.id, EvidenceFile.metadata_).where(EvidenceFile.id.in_(ids)))
            if (m or {}).get("phone_intent")}
