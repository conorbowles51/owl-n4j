"""Corrections on phone data (02 section 10): one captured value, and a device clock offset for a period.

A correction is a decision first (``correct_phone_value`` on the record, ``set_phone_clock_offset`` on the phone,
both with the person's own reason), then a row (``phone_value_corrections``) in the same transaction. Nothing
captured is changed: the next reading of the phone writes the corrected value as the effective one beside the
machine value, and every screen, search, thread document and count reads the effective one. An undo is a
correction back to the machine text; the chain stays.

What can be corrected here: a time (``TimeStamp``) and a text value (``String``: a body, a name, a number as
written). A phone's saved names are evidence of that phone and are not corrected; a case label is set instead
(``set_phone_identity_label``).
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

NS = uuid.UUID("0b8e3f41-7c2d-4a9e-b1f6-5e3a9d0c7b12")
MAX_OFFSET_SECONDS = 7 * 24 * 3600


class CorrectionError(ValueError):
    status = 422


class StaleCorrection(CorrectionError):
    status = 409


def parse_instant(value: str):
    """An ISO 8601 time with its offset (``2023-03-14T15:07:12-04:00`` or ``...Z``). A time without an offset is
    refused: which moment it names is the question being corrected."""
    s = (value or "").strip()
    if not s:
        raise CorrectionError("Enter the corrected time.")
    try:
        t = datetime.fromisoformat(s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s)
    except ValueError as exc:
        raise CorrectionError("Write the time as 2023-03-14T15:07:12-04:00, with its offset from UTC.") from exc
    if t.tzinfo is None:
        raise CorrectionError("Include the offset from UTC (for example -04:00), so the time names one moment.")
    return t.astimezone(timezone.utc)


def current(conn, extraction_id) -> dict:
    """``{(record_uid, field_path, value_index): (corrected_text, value_type)}`` in effect on a phone."""
    return {(r[0], r[1], r[2]): (r[3], r[4]) for r in conn.execute(text(
        "SELECT record_uid, field_path, value_index, corrected_text, value_type FROM phone_value_corrections WHERE "
        "extraction_id = :e AND superseded_by_id IS NULL AND corrected_text IS DISTINCT FROM machine_text"),
        {"e": extraction_id})}


def _offset_periods(conn, extraction_id) -> dict:
    """``{(from, to): (seconds, decision_id)}`` as written, the latest decision per period."""
    latest = {}
    for did, after in conn.execute(text(
            "SELECT id, after FROM adjudications WHERE subject_type = 'phone_extraction' AND subject_id = :e AND "
            "decision = 'set_phone_clock_offset' ORDER BY subject_sequence"), {"e": extraction_id}):
        a = after or {}
        if "offset_seconds" in a:
            latest[(a.get("from"), a.get("to"))] = (int(a["offset_seconds"]), did)
    return latest


def clock_offsets(conn, extraction_id) -> list:
    """``[(start, end, seconds, decision_id)]`` from ``set_phone_clock_offset``; for one period the latest decision
    stands, and an offset of 0 ends it."""
    out = [(parse_instant(a) if a else None, parse_instant(b) if b else None, secs, did)
           for (a, b), (secs, did) in _offset_periods(conn, extraction_id).items() if secs]
    return sorted(out, key=lambda x: (x[0] or datetime.min.replace(tzinfo=timezone.utc)))


def effective_instant(machine, corrected_text, offsets):
    """(instant, basis): the corrected time, else the machine time moved by a clock offset whose period holds it,
    else the machine time."""
    if corrected_text is not None:
        return parse_instant(corrected_text), "corrected"
    if machine is not None:
        for start, end, secs, _ in offsets:
            if (start is None or machine >= start) and (end is None or machine < end):
                return machine + timedelta(seconds=secs), "clock_offset"
    return machine, ("report" if machine is not None else None)


def _machine(conn, record_uid, field_path, value_index):
    """The current reading of one value: (extraction_id, case_id, value_type, machine_text, instant)."""
    t = conn.execute(text(
        "SELECT v.extraction_id, v.case_id, v.original_text, v.instant FROM phone_time_values v JOIN "
        "phone_interpretation_state s ON s.extraction_id = v.extraction_id AND s.generation = v.generation WHERE "
        "v.record_uid = :r AND v.field_path = :f AND v.value_index = :i"),
        {"r": record_uid, "f": field_path, "i": value_index}).first()
    if t is not None:
        return t[0], t[1], "TimeStamp", t[2], t[3]
    x = conn.execute(text(
        "SELECT x.extraction_id, x.case_id, x.value, x.is_sensitive FROM phone_texts x JOIN phone_interpretation_state s "
        "ON s.extraction_id = x.extraction_id AND s.generation = x.generation WHERE x.record_uid = :r AND "
        "x.field_path = :f AND x.value_index = :i"), {"r": record_uid, "f": field_path, "i": value_index}).first()
    if x is not None:
        return x[0], x[1], "String", x[2], bool(x[3])
    return None


def _sensitive_paths(conn, record_uid) -> set:
    """``(field_path, value_index)`` of the record's sensitive values (05 section 3.8)."""
    return {(r[0], r[1]) for r in conn.execute(text(
        "SELECT x.field_path, x.value_index FROM phone_texts x JOIN phone_interpretation_state s ON s.extraction_id = "
        "x.extraction_id AND s.generation = x.generation WHERE x.record_uid = :r AND x.is_sensitive"),
        {"r": record_uid})}


def chain(conn, record_uid, field_path=None, value_index=None) -> list:
    """Every correction of a record's values, oldest first, with who decided and why."""
    q = ("SELECT c.id, c.field_path, c.value_index, c.value_type, c.machine_text, c.corrected_text, "
         "c.superseded_by_id, c.created_at, a.actor_name, a.reason FROM phone_value_corrections c JOIN adjudications a "
         "ON a.id = c.decision_id WHERE c.record_uid = :r")
    p = {"r": record_uid}
    hidden = _sensitive_paths(conn, record_uid)
    if field_path is not None:
        q += " AND c.field_path = :f AND c.value_index = :i"
        p.update(f=field_path, i=value_index or 0)
    from services.phone.sensitive import MASK
    out = []
    for r in conn.execute(text(q + " ORDER BY c.created_at, c.id"), p):
        masked = (r[1], r[2]) in hidden  # a sensitive value is never shown through its corrections either
        out.append({"id": str(r[0]), "field_path": r[1], "value_index": r[2], "value_type": r[3],
                    "machine_text": MASK if masked else r[4], "corrected_text": MASK if masked else r[5],
                    "masked": masked, "current": r[6] is None, "at": r[7].isoformat() if r[7] else None,
                    "by": r[8], "reason": r[9], "is_undo": r[5] == r[4]})
    return out


def revision(conn, record_uid, field_path, value_index) -> str:
    rows = [c["id"] for c in chain(conn, record_uid, field_path, value_index)]
    return hashlib.sha256("|".join(rows).encode()).hexdigest()[:32]


def correct_value(db, *, case_id, record_uid, field_path, value_index=0, corrected_text, reason, actor,
                  expected_revision=None) -> dict:
    """Record a correction of one captured value. The phone re-reads with it; the original stays visible."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from postgres.models.phone_identity import PhoneRecordSubject
    from services.financial import decisions
    if not reason or not reason.strip():
        raise CorrectionError("A correction needs a reason in your own words.")
    conn = db.connection()
    found = _machine(conn, record_uid, field_path, value_index)
    if found is None or str(found[1]) != str(case_id):
        raise CorrectionError("That value is not in this case.")
    ext, _, value_type, machine_text, sensitive_value = found
    if sensitive_value is True:
        raise CorrectionError("This value is sensitive and stays hidden, so it cannot be corrected here.")
    if expected_revision is not None and expected_revision != revision(conn, record_uid, field_path, value_index):
        raise StaleCorrection("Someone else corrected this value while you were looking. Their change is shown. "
                              "Your correction was not saved.")
    corrected = corrected_text if corrected_text is not None else ""
    if value_type == "TimeStamp":
        parse_instant(corrected)
        corrected = corrected.strip()
    elif not corrected.strip():
        raise CorrectionError("Enter the corrected value. To go back to what the phone recorded, undo the correction.")
    prior = conn.execute(text(
        "SELECT id, corrected_text FROM phone_value_corrections WHERE record_uid = :r AND field_path = :f AND "
        "value_index = :i AND superseded_by_id IS NULL"), {"r": record_uid, "f": field_path, "i": value_index}).first()
    was = prior[1] if prior is not None else machine_text
    if corrected == was:
        raise CorrectionError("That is already the value in effect.")
    subject = db.get(PhoneRecordSubject, record_uid)
    if subject is None:
        doc, ordinal = conn.execute(text(
            "SELECT document_index, ordinal FROM phone_record_summaries r JOIN phone_interpretation_state s ON "
            "s.extraction_id = r.extraction_id AND s.generation = r.generation WHERE r.record_uid = :r"),
            {"r": record_uid}).one()
        subject = PhoneRecordSubject(id=record_uid, case_id=case_id, extraction_id=ext, document_index=doc,
                                     ordinal=ordinal)
        db.add(subject)
        db.flush()
    key = "%s#%d" % (field_path, value_index)
    row = decisions.record(db, case_id=case_id, subject=subject, subject_type=AdjudicationSubject.phone_record,
                           decision=AdjudicationDecision.correct_phone_value, reason=reason.strip(), actor=actor,
                           before={key: was}, after={key: corrected})
    new_id = uuid.uuid4()
    if prior is not None:
        # one current row per value (unique index): the earlier row is retired first, then points at its successor
        conn.execute(text("UPDATE phone_value_corrections SET superseded_by_id = id WHERE id = :p"), {"p": prior[0]})
    conn.execute(text(
        "INSERT INTO phone_value_corrections (id, case_id, extraction_id, record_uid, field_path, value_index, "
        "value_type, machine_text, corrected_text, decision_id) VALUES (:id, :c, :e, :r, :f, :i, :t, :m, :v, :d)"),
        {"id": new_id, "c": case_id, "e": ext, "r": record_uid, "f": field_path, "i": value_index, "t": value_type,
         "m": machine_text, "v": corrected, "d": row.id})
    if prior is not None:
        conn.execute(text("UPDATE phone_value_corrections SET superseded_by_id = :n WHERE id = :p"),
                     {"n": new_id, "p": prior[0]})
    from services import manual_changes
    manual_changes.record_change(db, "phone_value", case_id, {"type": "phone_record", "id": str(record_uid)},
                                 {key: was}, {key: corrected}, actor, reason.strip(), field=field_path,
                                 link="/cases/%s/phone-review" % case_id,
                                 change_type="change",
                                 pattern_key=manual_changes.make_pattern_key("phone_value", field_path))
    return {"decision_id": str(row.id), "correction_id": str(new_id), "extraction_id": str(ext),
            "machine_text": machine_text, "corrected_text": corrected, "is_undo": corrected == machine_text,
            "revision": revision(conn, record_uid, field_path, value_index)}


def set_clock_offset(db, *, case_id, extraction_id, offset_seconds, start=None, end=None, reason, actor) -> dict:
    """A device clock that was off by ``offset_seconds`` (added to the machine time) between ``start`` and ``end``
    (open ends allowed). An offset of 0 for the same period ends it."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from postgres.models.phone_extraction import PhoneExtraction
    from services.financial import decisions
    if not reason or not reason.strip():
        raise CorrectionError("A clock offset needs a reason in your own words.")
    if not isinstance(offset_seconds, int) or abs(offset_seconds) > MAX_OFFSET_SECONDS:
        raise CorrectionError("The offset is a whole number of seconds, at most seven days either way.")
    for v in (start, end):
        if v:
            parse_instant(v)
    if start and end and parse_instant(start) >= parse_instant(end):
        raise CorrectionError("The period must end after it starts.")
    ext = db.get(PhoneExtraction, extraction_id)
    if ext is None or str(ext.case_id) != str(case_id):
        raise CorrectionError("That phone is not in this case.")
    before = _offset_periods(db.connection(), extraction_id).get((start, end), (0, None))[0]
    row = decisions.record(db, case_id=case_id, subject=ext, subject_type=AdjudicationSubject.phone_extraction,
                           decision=AdjudicationDecision.set_phone_clock_offset, reason=reason.strip(), actor=actor,
                           before={"offset_seconds": before, "from": start, "to": end},
                           after={"offset_seconds": offset_seconds, "from": start, "to": end})
    from services import manual_changes
    manual_changes.record_change(db, "phone_clock_offset", case_id, {"type": "phone_extraction", "id": str(extraction_id)},
                                 {"offset_seconds": before, "from": start, "to": end},
                                 {"offset_seconds": offset_seconds, "from": start, "to": end}, actor, reason.strip(),
                                 link="/cases/%s/phone-review" % case_id,
                                 pattern_key=manual_changes.make_pattern_key("phone_clock_offset"))
    return {"decision_id": str(row.id), "offset_seconds": offset_seconds}


def _latest(conn, extraction_id, decision):
    """The latest decision of this kind on a phone, with who, when and why."""
    return conn.execute(text(
        "SELECT id, after, before, actor_name, created_at, reason FROM adjudications WHERE subject_type = "
        "'phone_extraction' AND subject_id = :e AND decision = :d ORDER BY subject_sequence DESC LIMIT 1"),
        {"e": extraction_id, "d": decision}).one_or_none()


def decided_setting(conn, extraction_id, decision, key):
    """The value a phone setting decision holds now; None when there is none or the last one cleared it."""
    r = _latest(conn, extraction_id, decision)
    return (r.after or {}).get(key) if r else None


def _setting(db, *, case_id, extraction_id, decision, key, value, computed, reason, actor, feed_kind, words):
    """One phone setting (02 section 8.8). The decision is the only write; the sweep re-reads the phone through the
    production pass because the decision changes the phone's decision revision (5.7). ``before`` keeps what was
    decided, which is what an undo goes back to, and the value the phone had without any decision. ``value`` None
    clears the decision. A setting decided twice to one value is refused: nothing would change."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from postgres.models.phone_extraction import PhoneExtraction
    from services import manual_changes
    from services.financial import decisions
    if not reason or not reason.strip():
        raise CorrectionError("%s needs a reason in your own words." % words)
    ext = db.get(PhoneExtraction, extraction_id)
    if ext is None or str(ext.case_id) != str(case_id):
        raise CorrectionError("That phone is not in this case.")
    was = decided_setting(db.connection(), extraction_id, decision, key)
    if was == value:
        raise CorrectionError("That is already the value in effect.")
    before, after = {key: was, "computed": computed}, {key: value, "computed": computed}
    row = decisions.record(db, case_id=case_id, subject=ext, subject_type=AdjudicationSubject.phone_extraction,
                           decision=AdjudicationDecision(decision), reason=reason.strip(), actor=actor,
                           before=before, after=after)
    manual_changes.record_change(db, feed_kind, case_id, {"type": "phone_extraction", "id": str(extraction_id)},
                                 before, after, actor, reason.strip(), link="/cases/%s/phones/%s" % (case_id, extraction_id),
                                 pattern_key=manual_changes.make_pattern_key(feed_kind))
    return {"decision_id": str(row.id), key: value, "before": was, "computed": computed}


def set_default_region(db, *, case_id, extraction_id, region, reason, actor) -> dict:
    """``set_phone_default_region`` (02 sections 8.3, 8.8): the country numbers written without + are read in on this
    phone. None clears the decision, so the case setting or the assumed default applies again."""
    from services.phone import numbers
    from services.phone.mappings import apply
    if region is not None:
        region = region.strip().upper()
        if region not in numbers.regions():
            raise CorrectionError("Choose a country from the list.")
    return _setting(db, case_id=case_id, extraction_id=extraction_id, decision="set_phone_default_region",
                    key="default_region", value=region, computed=_undecided_region(db.connection(), extraction_id),
                    reason=reason, actor=actor, feed_kind="phone_default_region", words="Setting the country")


def _undecided_region(conn, extraction_id):
    """The region this phone reads under with no decision on it (02 section 8.3 steps 2 and 3)."""
    case_region = conn.execute(text(
        "SELECT c.phone_default_region FROM cases c JOIN phone_extractions e ON e.case_id = c.id WHERE e.id = :e"),
        {"e": extraction_id}).scalar()
    return case_region or "US"


def _valid_zone(zone):
    from services.phone import time_display
    if zone is not None and not time_display.valid_zone(zone):
        raise CorrectionError("Choose a time zone from the list (for example America/New_York).")
    return zone


def set_device_zone(db, *, case_id, extraction_id, zone, reason, actor) -> dict:
    """``set_phone_device_zone`` (02 section 4.2): the zone this phone kept. The report's value stays in the decision's
    ``before`` and on the capture row; every screen reads ``pv_extraction.device_zone``. None clears the decision."""
    computed = db.connection().execute(text("SELECT device_zone FROM phone_extractions WHERE id = :e"),
                                       {"e": extraction_id}).scalar()
    return _setting(db, case_id=case_id, extraction_id=extraction_id, decision="set_phone_device_zone",
                    key="device_zone", value=_valid_zone(zone), computed=computed, reason=reason, actor=actor,
                    feed_kind="phone_device_zone", words="Setting the time zone")


def apply_zone_to_offsetless(db, *, case_id, extraction_id, zone, reason, actor) -> dict:
    """``apply_phone_zone_to_offsetless`` (02 section 4.1 rule 2): read this phone's times written with no offset in
    this zone. The report's text and wall time stay; the instant is labelled as coming from the decision. None
    returns those times to "no offset in report"."""
    return _setting(db, case_id=case_id, extraction_id=extraction_id, decision="apply_phone_zone_to_offsetless",
                    key="offsetless_zone", value=_valid_zone(zone), computed=None, reason=reason, actor=actor,
                    feed_kind="phone_offsetless_zone", words="Applying a zone")


def zone_time(wall, zone_name):
    """A wall time read in a chosen zone, as UTC. A time the clocks skip or repeat takes zoneinfo's first reading."""
    from zoneinfo import ZoneInfo
    return wall.replace(tzinfo=ZoneInfo(zone_name)).astimezone(timezone.utc)


OWNER_NAME_LIMIT = 120


def set_owner(db, *, case_id, extraction_id, identity_key=None, reason, actor, owner_name=None) -> dict:
    """``set_phone_owner`` (8.8, 03 section 7.3; lx-phoneopen C): a person says whose phone this is, by a number,
    by a name, or both, with a reason. The number must be one this phone shows (an owner candidate or a party to
    its messages and calls); a name is the person's own words, for a phone whose number is not in the extraction
    or whose owner is known by name. Loupe's own suggestions stay visible beside it."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from postgres.models.phone_extraction import PhoneExtraction
    from services import manual_changes
    from services.financial import decisions
    from services.phone import identities, overview
    if not reason or not reason.strip():
        raise CorrectionError("Setting the owner needs a reason in your own words.")
    identity_key = (identity_key or "").strip() or None
    owner_name = " ".join((owner_name or "").split()) or None
    if owner_name is not None and len(owner_name) > OWNER_NAME_LIMIT:
        raise CorrectionError("An owner's name can be up to %d characters." % OWNER_NAME_LIMIT)
    if identity_key is None and owner_name is None:
        raise CorrectionError("Choose a number or type the owner's name.")
    ext = db.get(PhoneExtraction, extraction_id)
    if ext is None or str(ext.case_id) != str(case_id):
        raise CorrectionError("That phone is not in this case.")
    conn = db.connection()
    if identity_key is not None:
        seen = conn.execute(text(
            "SELECT 1 FROM pv_owner_candidate WHERE extraction_id = :e AND identity_key = :k UNION ALL "
            "SELECT 1 FROM pv_comm_party WHERE extraction_id = :e AND identity_key = :k LIMIT 1"),
            {"e": extraction_id, "k": identity_key}).first()
        if seen is None:
            raise CorrectionError("That number does not appear on this phone.")
    before_keys = list(identities.owner(conn, extraction_id).get("owner_identity_keys") or [])
    before_name = (overview.owner_name_decision(conn, extraction_id) or {}).get("name")
    before, after = {}, {}  # the same fields on both sides, so the pair reads as a diff
    if identity_key is not None:
        before["owner_identity_keys"] = before_keys
        after["owner_identity_keys"] = [identity_key]
    if owner_name is not None:
        before["owner_name"] = before_name
        after["owner_name"] = owner_name
    if before == after:
        # The owner is already this one: the person gives a new reason. It is kept as a review of the owner (no
        # change claimed), so the earlier reason stays in the record beside it and the owner is unchanged.
        row = decisions.record(db, case_id=case_id, subject=ext, subject_type=AdjudicationSubject.phone_extraction,
                               decision=AdjudicationDecision.set_phone_owner, reason=reason.strip(), actor=actor,
                               before=None, after=None)
        return {"decision_id": str(row.id), "owner_identity_keys": before.get("owner_identity_keys", before_keys),
                "owner_name": before_name, "unchanged": True}
    row = decisions.record(db, case_id=case_id, subject=ext, subject_type=AdjudicationSubject.phone_extraction,
                           decision=AdjudicationDecision.set_phone_owner, reason=reason.strip(), actor=actor,
                           before=before, after=after)
    manual_changes.record_change(db, "phone_owner", case_id, {"type": "phone_extraction", "id": str(extraction_id)},
                                 before, after, actor, reason.strip(), link="/cases/%s/phones/%s" % (case_id, extraction_id),
                                 pattern_key=manual_changes.make_pattern_key("phone_owner"))
    return {"decision_id": str(row.id), "owner_identity_keys": after.get("owner_identity_keys", before_keys),
            "owner_name": owner_name if owner_name is not None else before_name}


LABEL_LIMIT = 40
NO_REASON = "No reason given."


def set_label(db, *, case_id, extraction_id, label, reason, actor) -> dict:
    """``set_phone_label`` (02 section 12.3): a person names a phone. The name replaces the computed one (the
    ``C<digits>`` token in the report's file name, else ``Phone <n>``) everywhere the phone is named; the computed
    name stays in the decision's ``before``. Naming is one step (lx-phoneopen B): a name is how people refer to a
    phone, not a finding, so the reason is optional and the record says when none was given."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from postgres.models.phone_extraction import PhoneExtraction
    from services import manual_changes
    from services.financial import decisions
    from services.phone import readings
    reason = (reason or "").strip() or NO_REASON
    label = " ".join((label or "").split())
    if not label:
        raise CorrectionError("Type a name for this phone.")
    if len(label) > LABEL_LIMIT:
        raise CorrectionError("A phone's name can be at most %d characters." % LABEL_LIMIT)
    ext = db.get(PhoneExtraction, extraction_id)
    if ext is None or str(ext.case_id) != str(case_id):
        raise CorrectionError("That phone is not in this case.")
    before = readings.phone_labels(db.connection(), case_id).get(str(extraction_id))
    row = decisions.record(db, case_id=case_id, subject=ext, subject_type=AdjudicationSubject.phone_extraction,
                           decision=AdjudicationDecision.set_phone_label, reason=reason.strip(), actor=actor,
                           before={"label": before}, after={"label": label})
    manual_changes.record_change(db, "phone_label", case_id, {"type": "phone_extraction", "id": str(extraction_id)},
                                 {"label": before}, {"label": label}, actor, reason.strip(),
                                 link="/cases/%s/phones/%s" % (case_id, extraction_id),
                                 pattern_key=manual_changes.make_pattern_key("phone_label"))
    return {"decision_id": str(row.id), "label": label, "before": before}


def record_decision_ids(conn, extraction_id) -> list:
    """Value corrections on this phone's records, for the decision revision (a correction re-derives the phone)."""
    return [str(r[0]) for r in conn.execute(text(
        "SELECT decision_id FROM phone_value_corrections WHERE extraction_id = :e ORDER BY created_at, id"),
        {"e": extraction_id})]


def held_reconciliations(conn, extraction_id) -> list:
    """The latest reconciliation per document that differs (01 section 8.4), with whether a person accepted exactly
    these differences (``accept_phone_reconciliation_difference``, 02 decision 37) and, if so, who, when and why."""
    accepted = {}
    for did, after, reason, name, at in conn.execute(text(
            "SELECT id, after, reason, actor_name, created_at FROM adjudications WHERE subject_type = 'phone_extraction' "
            "AND subject_id = :e AND decision = 'accept_phone_reconciliation_difference' ORDER BY subject_sequence"),
            {"e": str(extraction_id)}):
        for a in (after or {}).get("accepted_documents") or []:
            accepted[int(a["document_index"])] = {"reconciliation_id": a["reconciliation_id"], "decision_id": str(did),
                                                  "reason": reason, "by": name, "at": at.isoformat() if at else None}
    out = []
    for r in conn.execute(text(
            "SELECT DISTINCT ON (r.document_index) r.id::text AS id, r.document_index, r.result, r.differences, "
            "r.difference_count, r.ran_at, d.path FROM phone_reconciliations r LEFT JOIN phone_extraction_documents d "
            "ON d.extraction_id = r.extraction_id AND d.document_index = r.document_index WHERE r.extraction_id = :e "
            "ORDER BY r.document_index, r.ran_at DESC"), {"e": str(extraction_id)}):
        if r.result == "exact":
            continue
        acc = accepted.get(r.document_index)
        if acc is not None and acc["reconciliation_id"] != r.id:
            # a later reading differs again: the earlier acceptance covers the earlier differences only, unless they
            # are exactly the same (as the capture's own check decides, evidence-engine reconcile.is_accepted)
            prev = conn.execute(text("SELECT differences FROM phone_reconciliations WHERE id::text = :i"),
                                {"i": acc["reconciliation_id"]}).scalar()
            if _diff_key(prev) != _diff_key(r.differences):
                acc = None
        out.append({"document_index": r.document_index, "reconciliation_id": r.id, "document": (r.path or "")
                    .rsplit("/", 1)[-1] or None, "difference_count": int(r.difference_count or 0),
                    "differences": list(r.differences or []), "accepted": acc})
    return out


def _diff_key(diffs):
    return sorted((d.get("path"), d.get("measure"), d.get("attribute") or "", d.get("source"), d.get("captured"))
                  for d in (diffs or []))


def accept_reconciliation_difference(db, *, case_id, extraction_id, reason, actor) -> dict:
    """``accept_phone_reconciliation_difference`` (02 decision 37, 03 section 7.3, 07 J-1 "Accept the difference"):
    a person accepts, with a typed reason, the differences the check found on every held document of this phone.
    The reconciliation rows stay as they are (the phone stays ``Partly read``); the capture is resumed and passes
    only these exact differences. Keep held is the absence of this decision: nothing is written."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from postgres.models.phone_extraction import PhoneExtraction
    from services import manual_changes
    from services.financial import decisions
    if not reason or not reason.strip():
        raise CorrectionError("Accepting the difference needs a reason in your own words.")
    ext = db.get(PhoneExtraction, extraction_id)
    if ext is None or str(ext.case_id) != str(case_id):
        raise CorrectionError("That phone is not in this case.")
    held = held_reconciliations(db.connection(), extraction_id)
    todo = [h for h in held if h["accepted"] is None]
    if not todo:
        raise StaleCorrection("Nothing on this phone is held: every difference the check found is already accepted, "
                              "or the report matched its own counts.")
    before = [{"document_index": h["document_index"], "reconciliation_id": h["accepted"]["reconciliation_id"]}
              for h in held if h["accepted"]]
    after = [{"document_index": h["document_index"], "reconciliation_id": h["reconciliation_id"],
              "difference_count": h["difference_count"]} for h in todo]
    row = decisions.record(db, case_id=case_id, subject=ext, subject_type=AdjudicationSubject.phone_extraction,
                           decision=AdjudicationDecision.accept_phone_reconciliation_difference, reason=reason.strip(),
                           actor=actor, before={"accepted_documents": before}, after={"accepted_documents": after})
    manual_changes.record_change(db, "phone_reconciliation", case_id, {"type": "phone_extraction", "id": str(extraction_id)},
                                 {"accepted_documents": before}, {"accepted_documents": after}, actor, reason.strip(),
                                 link="/cases/%s/phones/%s" % (case_id, extraction_id),
                                 pattern_key=manual_changes.make_pattern_key("phone_reconciliation", "accepted_documents", "reconcile", ext.form or ""), source="phone")
    return {"decision_id": str(row.id), "accepted_documents": after,
            "differences": sum(a["difference_count"] for a in after), "engine_job_id":
            str(ext.engine_job_id) if getattr(ext, "engine_job_id", None) else None}
