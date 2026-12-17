"""The record behind a line, and the case's phone list (docs/cellebrite/03 sections 3.6, 4.4).

``record_detail`` gives the record panel everything the report holds for one record: every field in capture order
with every value (not only the first), nested records to any depth, attributes, every time with its original text,
linked files by all three mechanisms with their verification state, the source-row statement, corrections with the
original beside the corrected value, and the record's state. A record of another case is not found (3.11: 404, so
ids do not leak existence across matters).

``phones`` is ``GET /api/phones``: one ``PhoneSummary`` per phone in the case.
"""
from __future__ import annotations

import os

from sqlalchemy import text

from services.phone import body as B
from services.phone import corrections, readings
from services.phone import time_display as T
from services.phone.labels import LabelContext

from services.phone.source_db import SOURCE_ROW_ABSENT  # noqa: F401 (the sentence other screens share)
ABSENCE = {
    "no_reference": "This record does not refer to a file.",
    "missing": "The report refers to a file that is not in the production.",
    "mismatch": "The file in the production does not match the hash in the report.",
    "no_hash": "The report gave no hash for this file, so it could not be checked.",
    "not_interpreted": "Captured, not yet interpreted.",
}
VERIFICATION_WORDS = {
    "missing": "File missing from production", "no_local_path": "No file path in report",
    "empty_placeholder": "Empty placeholder in production", "size_mismatch": "File size differs from report",
    "mismatch": "File does not match its hash", "no_hash": "File not checked", "match": None,
}


class NotFound(LookupError):
    pass


def _locate(conn, case_id, record_uid):
    return conn.execute(text(
        "SELECT s.extraction_id, s.document_index, s.ordinal, s.model_type, s.deleted_state, s.decoding_confidence, "
        "s.source_index, s.interpretation_level, s.parent_record_uid, s.root_record_uid, s.title, s.flags FROM "
        "phone_record_summaries s JOIN phone_interpretation_state st ON st.extraction_id = s.extraction_id AND "
        "st.generation = s.generation JOIN phone_extractions e ON e.id = s.extraction_id AND e.standing = 'active' "
        "WHERE s.record_uid = CAST(:u AS uuid) AND s.case_id = CAST(:c AS uuid)"),
        {"u": str(record_uid), "c": str(case_id)}).first()


def record_detail(conn, case_id, record_uid, zone="UTC") -> dict:
    loc = _locate(conn, case_id, record_uid)
    if loc is None:
        raise NotFound("record not in this case")
    ext = str(loc.extraction_id)
    doc = conn.execute(text(
        "SELECT path, sha256 FROM phone_extraction_documents WHERE extraction_id = :e AND document_index = :d"),
        {"e": ext, "d": loc.document_index}).first()
    label = readings.phone_labels(conn, case_id).get(ext, "Phone")
    meta = conn.execute(text(
        "SELECT report_version, producer_version, extraction_type FROM phone_extractions WHERE id = :e"),
        {"e": ext}).first()
    # the records this one sits inside, nearest first, up to the top record (a Party opens with its message and chat)
    parents, up, seen = [], loc.parent_record_uid, set()
    while up is not None and str(up) not in seen and len(parents) < 32:
        seen.add(str(up))
        p = conn.execute(text(
            "SELECT record_uid, model_type, title, parent_record_uid FROM phone_record_summaries WHERE record_uid = :u "
            "AND extraction_id = :e"), {"u": str(up), "e": ext}).first()
        if p is None:
            break
        parents.append({"record_uid": str(p.record_uid), "model_type": p.model_type, "title": p.title})
        up = p.parent_record_uid
    bodies = {}

    def body_of(ordinal):
        if ordinal not in bodies:
            r = conn.execute(text(
                "SELECT ordinal, model_type, source_model_id, deleted_state, body FROM phone_records WHERE "
                "extraction_id = :e AND document_index = :d AND ordinal = :o"),
                {"e": ext, "d": loc.document_index, "o": ordinal}).first()
            bodies[ordinal] = r
        return bodies[ordinal]

    times = {}
    for t in conn.execute(text(
            "SELECT record_uid, field_path, value_index, instant, original_text, offset_present, local_wall_time, "
            "instant_basis FROM pv_time WHERE extraction_id = :e AND (record_uid = CAST(:u AS uuid) OR record_uid IN (SELECT "
            "record_uid FROM phone_record_summaries WHERE root_record_uid = CAST(:u AS uuid) OR parent_record_uid = "
            "CAST(:u AS uuid)))"), {"e": ext, "u": str(record_uid)}):
        times[(str(t.record_uid), t.field_path, t.value_index)] = t
    # a nested record's path carries its place in its parent (``Messages[2].TimeStamp``); its values are read by name
    times_by_name = {(uid, path.rsplit(".", 1)[-1], index): t for (uid, path, index), t in times.items()}

    from services.phone import ids

    def detail(ordinal, depth=0):
        r = body_of(ordinal)
        if r is None:
            return None
        uid = str(ids.record_uid(ext, loc.document_index, ordinal))
        fields = []
        for fv in B.fields(r.body):
            vals = []
            for v in fv.values:
                item = {"index": v.index, "type": v.type, "text": v.text, "empty": v.is_empty}
                t = times_by_name.get((uid, fv.name, v.index))
                if v.type == "TimeStamp" or t is not None:
                    item["time"] = {
                        "original_text": t.original_text if t else v.text,
                        "offset_present": bool(t.offset_present) if t else None,
                        "full": T.format_decided(t.instant, zone, t.instant_basis) if t and t.instant else
                        (T.format_wall(t.local_wall_time) if t and t.local_wall_time else T.NO_TIME),
                        "instant": T.iso(t.instant) if t and t.instant else None,
                    }
                vals.append(item)
            fields.append({"name": fv.name, "kind": fv.kind, "data_type": ", ".join(fv.value_types) or None,
                           "values": vals, "attributes": fv.attrs,
                           "children": [c for c in (detail(o, depth + 1) for o in fv.children) if c],
                           "file_ordinals": fv.files})
        return {"record_uid": uid, "model_type": r.model_type, "cellebrite_id": r.source_model_id,
                "deleted_state": r.deleted_state, "attributes": B.model_attrs(r.body), "fields": fields}

    root = detail(loc.ordinal)
    # sensitive values are shown masked until a person presses Reveal (05 section 3.8)
    from services.phone import sensitive
    sensitive.mask_detail(root)
    files = []
    for a in conn.execute(text(
            "SELECT a.record_uid, a.mechanism, a.reference_text, a.resolved, a.ambiguous, f.file_uid, f.local_path, "
            "f.category, f.size, f.verification, f.declared_md5, f.declared_sha256, f.disk_md5, f.disk_sha256, "
            "f.declared_size, f.disk_size, pf.body AS file_body FROM pv_attachment_link a LEFT JOIN pv_file f ON "
            "f.file_uid = a.file_uid LEFT JOIN phone_files pf ON pf.file_uid = f.file_uid "
            "WHERE a.extraction_id = :e AND (a.record_uid = CAST(:u AS uuid) OR a.record_uid IN (SELECT record_uid FROM "
            "phone_record_summaries WHERE parent_record_uid = CAST(:u AS uuid) OR root_record_uid = CAST(:u AS uuid)))"),
            {"e": ext, "u": str(record_uid)}):
        if a.file_uid is None:
            absence = ABSENCE["missing"]
        elif a.verification in ("missing", "no_local_path"):
            absence = ABSENCE["missing"]
        elif a.verification == "mismatch":
            absence = ABSENCE["mismatch"]
        elif a.verification == "no_hash":
            absence = ABSENCE["no_hash"]
        else:
            absence = None
        files.append({"record_uid": str(a.record_uid), "file_uid": str(a.file_uid) if a.file_uid else None,
                      "mechanism": a.mechanism, "reference": a.reference_text, "path": a.local_path,
                      "original_path": _file_attr(a.file_body, "path"),
                      "category": a.category, "size": a.size, "verification": a.verification,
                      "badge": VERIFICATION_WORDS.get(a.verification) if a.verification else None,
                      "hashes": {"stated_md5": a.declared_md5, "stated_sha256": a.declared_sha256,
                                 "computed_md5": a.disk_md5, "computed_sha256": a.disk_sha256},
                      "sizes": {"stated": a.declared_size, "on_disk": a.disk_size}, "absence": absence})
    # where the report says this record was read from (05 section 17.2): never opened here, only stated
    from services.phone import source_db
    from services.phone_analysis import reparse_comparison
    sources = source_db.record_sources(conn, ext, loc.document_index, loc.ordinal)
    corr = [{"field_path": c["field_path"], "value_index": c["value_index"], "original": c["machine_text"],
             "corrected": c["corrected_text"], "masked": c["masked"], "current": c["current"], "is_undo": c["is_undo"],
             "reason": c["reason"], "by": c["by"], "at": c["at"]}
            for c in corrections.chain(conn, str(record_uid))]
    return {
        "record_uid": str(record_uid),
        "extraction": {"id": ext, "label": label,
                       # a renamed phone's name as its report gives it (None when nobody renamed it)
                       "report_label": readings.report_labels(conn, case_id).get(ext),
                       "report_filename": os.path.basename((doc.path if doc else "").replace("\\", "/")) or None,
                       "report_sha256": doc.sha256 if doc else None,
                       "report_version": meta.report_version if meta else None,
                       "producer": meta.producer_version if meta else None,
                       "extraction_type": meta.extraction_type if meta else None},
        "parents": parents,
        "model_type": loc.model_type, "cellebrite_id": root["cellebrite_id"] if root else None,
        "title": loc.title,
        "state": {"deleted_state": loc.deleted_state, "is_carved": False, "decoding_confidence": loc.decoding_confidence,
                  "source_index": loc.source_index, "interpretation_level": loc.interpretation_level},
        "fields": root["fields"] if root else [], "attributes": root["attributes"] if root else {},
        "times": [{"record_uid": k[0], "field_path": k[1], "value_index": k[2], "instant": T.iso(t.instant),
                   "full": T.format_decided(t.instant, zone, t.instant_basis) if t.instant else
                   (T.format_wall(t.local_wall_time) if t.local_wall_time else T.NO_TIME),
                   "original_text": t.original_text, "offset_present": bool(t.offset_present)}
                  for k, t in sorted(times.items(), key=lambda kv: (kv[0][0] != str(record_uid), kv[0][1], kv[0][2]))],
        "files": files, "files_absence": None if files else ABSENCE["no_reference"],
        "source_row": source_db.source_row(sources), "sources": sources,
        # 05 section 17.3: the same record as an independent tool read it, beside the report's, never merged
        "reparse": reparse_comparison.reparse_for_record(conn, case_id, record_uid),
        "corrections": corr, "interpretation_level": loc.interpretation_level, "zone": zone,
        # 03 section 3.6 item 7: Show on Map only when positioned, Show on Timeline only when the record has an entry,
        # Correct this value over exactly the values the correction route accepts (02 section 10.4)
        "position": _position(conn, case_id, record_uid),
        "on_timeline": _on_timeline(conn, case_id, record_uid),
        "on_case_timeline": _on_case_timeline(conn, case_id, record_uid),
        "message_dated": _message_dated(conn, case_id, record_uid),
        "correctable": correctable_values(conn, record_uid),
        "readings": _open_readings(conn, case_id, ext, loc.model_type, label),
        **_related(conn, ext, record_uid, loc, parents),
    }


def _related(conn, ext, record_uid, loc, parents) -> dict:
    """02 decision 39: a record under ``RelatedModels`` is a copy from another source, shown under its owner and marked.
    ``copy_of`` is the owner of a copy, ``related_copies`` the copies held by an owner."""
    from services.phone import type_lists
    copy = type_lists.COPY_FLAG in (loc.flags or [])
    copies = [{"record_uid": str(r.record_uid), "model_type": r.model_type, "title": r.title,
               "source_index": r.source_index} for r in conn.execute(text(
                   "SELECT s.record_uid, s.model_type, s.title, s.source_index FROM phone_record_summaries s JOIN "
                   "phone_interpretation_state st ON st.extraction_id = s.extraction_id AND st.generation = s.generation "
                   "WHERE s.parent_record_uid = CAST(:u AS uuid) AND s.extraction_id = :e AND :f = ANY(s.flags) ORDER BY "
                   "s.document_index, s.ordinal"), {"u": str(record_uid), "e": ext, "f": type_lists.COPY_FLAG})]
    return {"is_copy": copy, "copy_of": parents[0] if copy and parents else None, "related_copies": copies}


def _position(conn, case_id, record_uid):
    """The record's own position (``pv_location_point``), or None: Show on Map is offered only when positioned."""
    r = conn.execute(text(
        "SELECT point_uid, lat, lon FROM pv_location_point WHERE case_id = :c AND (record_uid = CAST(:u AS uuid) OR "
        "coordinate_record_uid = CAST(:u AS uuid)) ORDER BY point_uid LIMIT 1"), {"c": case_id, "u": str(record_uid)}).first()
    return {"point_uid": str(r.point_uid), "lat": float(r.lat), "lon": float(r.lon)} if r is not None else None


def _on_timeline(conn, case_id, record_uid) -> bool:
    return conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM pv_comm_event WHERE case_id = :c AND record_uid = CAST(:u AS uuid)) OR EXISTS "
        "(SELECT 1 FROM pv_timeline_entry WHERE case_id = :c AND record_uid = CAST(:u AS uuid))"),
        {"c": case_id, "u": str(record_uid)}).scalar() is True


def _on_case_timeline(conn, case_id, record_uid):
    """The case Timeline event key when a person has added this record to the case Timeline, else None."""
    from services.timeline_entries import PREFIX, phone_source_uuid
    row = conn.execute(text(
        "SELECT id FROM timeline_entries WHERE case_id = :c AND source_kind = 'phone_record' AND source_id = CAST(:s AS uuid)"),
        {"c": str(case_id), "s": str(phone_source_uuid(str(record_uid)))}).first()
    return PREFIX + str(row.id) if row else None


def _message_dated(conn, case_id, record_uid) -> bool:
    """A dated message, call or email: Show on Map then opens the positions near it in time (03 section 3.6)."""
    return conn.execute(text(
        "SELECT EXISTS (SELECT 1 FROM pv_comm_event WHERE case_id = :c AND record_uid = CAST(:u AS uuid) AND "
        "sort_instant IS NOT NULL)"), {"c": case_id, "u": str(record_uid)}).scalar() is True


def correctable_values(conn, record_uid) -> list:
    """The record's own times and text values at the current reading that ``corrections.correct_value`` accepts,
    each with the machine text and the correction in effect (the original always kept). Sensitive values are left
    out: they stay hidden and cannot be corrected (05 section 3.8)."""
    from services.phone import corrections
    current = {}
    for r in conn.execute(text(
            "SELECT field_path, value_index, corrected_text FROM phone_value_corrections WHERE record_uid = "
            "CAST(:u AS uuid) AND superseded_by_id IS NULL AND corrected_text IS DISTINCT FROM machine_text"),
            {"u": str(record_uid)}):
        current[(r.field_path, r.value_index)] = r.corrected_text
    out = []
    for r in conn.execute(text(
            "SELECT v.field_path, v.value_index, 'TimeStamp' AS value_type, v.original_text AS machine FROM "
            "phone_time_values v JOIN phone_interpretation_state s ON s.extraction_id = v.extraction_id AND "
            "s.generation = v.generation WHERE v.record_uid = CAST(:u AS uuid) UNION ALL SELECT x.field_path, "
            "x.value_index, 'String', x.value FROM phone_texts x JOIN phone_interpretation_state s ON s.extraction_id = "
            "x.extraction_id AND s.generation = x.generation WHERE x.record_uid = CAST(:u AS uuid) AND NOT x.is_sensitive "
            "ORDER BY 1, 2"), {"u": str(record_uid)}):
        out.append({"field_path": r.field_path, "value_index": int(r.value_index), "value_type": r.value_type,
                    "machine_text": r.machine, "corrected_text": current.get((r.field_path, r.value_index)),
                    "revision": corrections.revision(conn, str(record_uid), r.field_path, r.value_index)})
    return out


def _file_attr(body, name):
    """An attribute of the report's file element (``path`` is where the file was on the phone)."""
    try:
        v = (body[1] or {}).get(name) if isinstance(body, list) else None
    except (IndexError, AttributeError):
        return None
    return v if isinstance(v, str) and v else None


def _open_readings(conn, case_id, ext, model_type, label) -> list:
    """The readings of this record's type on its phone that no person has checked yet (07 J-8b): the record panel
    offers each one beside its mark, and the choice opens that reading on Needs a decision, where its examples are."""
    from services.phone import reading_words
    means = reading_words.meanings(conn, [ext])
    return [{"id": str(r.id), "sentence": reading_words.for_row(label, r, means)["sentence"], "records": int(r.records_touched)}
            for r in conn.execute(text(
                "SELECT j.id, j.extraction_id, j.type_name, j.rule_part, j.rule_id, j.evidence, j.records_touched FROM phone_mapping_judgements j JOIN "
                "phone_interpretation_state s ON s.extraction_id = j.extraction_id AND s.generation = j.generation "
                "WHERE j.case_id = :c AND j.extraction_id = CAST(:e AS uuid) AND j.type_name = :t AND j.status = 'open' "
                "AND j.records_touched > 0 ORDER BY j.records_touched DESC, j.rule_id"),
                {"c": case_id, "e": ext, "t": model_type})]


def record_text(detail: dict) -> str:
    """``Copy record as text`` (3.7): every field as ``name: value`` lines, nested records indented."""
    lines = ["%s %s, record id %s" % (detail["extraction"]["label"], detail["model_type"], detail["cellebrite_id"])]

    def walk(fields, depth):
        pad = "  " * depth
        for f in fields:
            vals = []
            for v in f["values"]:
                if v.get("time"):
                    vals.append("%s (in the report: %s)" % (v["time"]["full"], v["time"]["original_text"]))
                elif not v["empty"]:
                    vals.append(v["text"] or "")
            if vals:
                lines.append("%s%s: %s" % (pad, f["name"], " | ".join(vals)))
            elif f["children"]:
                lines.append("%s%s:" % (pad, f["name"]))
            for ch in f["children"]:
                lines.append("%s  %s" % (pad, ch["model_type"]))
                walk(ch["fields"], depth + 2)

    walk(detail["fields"], 0)
    return "\n".join(lines)


# ---- phones --------------------------------------------------------------------------------------------------------

# A phone's counts on the phone list. Each names the phone's case as well as the phone, so the case-led indexes serve
# it (each event, point and time value carries its phone's case: 0 differ on live, 3 Dec). TEXTS_APART_SQL: SMS and
# MMS records not among the messages (lx-phoneopen; lx-phonecheck D).
TEXTS_APART_SQL = (
    "(SELECT count(*) FROM phone_record_summaries r JOIN phone_interpretation_state s ON s.extraction_id = "
    "r.extraction_id AND s.generation = r.generation WHERE r.extraction_id = x.extraction_id AND r.is_top_level AND "
    "r.model_type IN ('SMS', 'MMS') AND NOT EXISTS (SELECT 1 FROM pv_comm_event ev WHERE ev.case_id = x.case_id AND "
    "ev.extraction_id = x.extraction_id AND ev.model_type = r.model_type))")
COUNTS_SQL = (
    "(SELECT count(*) FROM pv_comm_event ev WHERE ev.case_id = x.case_id AND ev.extraction_id = x.extraction_id AND "
    "ev.kind = 'message') AS messages, (SELECT count(*) FROM pv_comm_event ev WHERE ev.case_id = x.case_id AND "
    "ev.extraction_id = x.extraction_id AND ev.kind = 'call') AS calls, (SELECT count(*) FROM pv_comm_event ev WHERE "
    "ev.case_id = x.case_id AND ev.extraction_id = x.extraction_id AND ev.kind = 'email') AS emails, (SELECT count(*) "
    "FROM pv_location_point p WHERE p.case_id = x.case_id AND p.extraction_id = x.extraction_id) AS locations, "
    "(SELECT count(*) FROM pv_file f WHERE f.extraction_id = x.extraction_id) AS files, (SELECT count(*) FROM "
    "pv_timeline_entry t WHERE t.case_id = x.case_id AND t.extraction_id = x.extraction_id) AS timeline_entries, "
    + TEXTS_APART_SQL + " AS texts_apart, ")


def phones(conn, case_id, extraction_id=None, ctx=None, counts=True) -> list:
    """``PhoneSummary`` for every phone in the case (4.4), active first, in capture order; with ``extraction_id``, that
    phone's alone (the Phone summary needs one, and counting every phone of a large case took seconds). ``ctx``: a
    ``LabelContext`` of the case in phone names, to reuse one already built. ``counts`` False leaves ``counts`` None,
    for a caller that counts the same things itself (the Phone summary)."""
    ctx = ctx or LabelContext(conn, case_id)
    rows = conn.execute(text(
        "SELECT x.*, %s(SELECT path FROM phone_extraction_documents d WHERE d.extraction_id = x.extraction_id AND "
        "d.document_index = 0) AS report_path FROM pv_extraction x WHERE x.case_id = :c%s ORDER BY x.standing <> "
        "'active', x.created_at, x.extraction_id" % (COUNTS_SQL if counts else "",
                                                     " AND x.extraction_id = CAST(:e AS uuid)" if extraction_id else "")),
        {"c": case_id, "e": str(extraction_id) if extraction_id else None}).fetchall()
    out = []
    from services.phone.readings import phone_tags
    tags = phone_tags(conn, case_id)
    from services.phone.readings import report_labels
    # a renamed phone keeps its report's name beside the new one, to match it to the extraction tool's report
    from_report = report_labels(conn, case_id) if any(t["person_label"] for t in tags.values()) else {}
    from services.phone import overview as OV
    # Loupe's suggested owner names, so tags name the person the owner card names; the label context has already
    # read every phone's owner candidates, so no second read
    for r in rows:
        ext = str(r.extraction_id)
        keys = ctx.owner_keys(ext)
        owner = OV.with_suggested_name(ctx.label(ext, identity_key=keys[0] if keys else None, role="owner_implicit"),
                                       OV.best_name(ctx.owner_name_candidates(ext)))
        device = _device(conn, ext)
        tag = tags.get(ext) or {"tag": "PH", "number": None, "person_label": None}
        out.append({"extraction_id": ext, "label": ctx.phone_label(ext), "owner": owner, "device": device,
                    "tag": tag["tag"], "tag_number": tag["number"], "person_label": tag["person_label"],
                    "short_name": tag_words(tag["tag"], owner.get("name"), tag["person_label"],
                                            confirmed=owner.get("owner_basis") == "manual"),
                    "state": r.state, "standing": r.standing, "ingest_progress": None if r.state == "ingested" else
                    _progress(conn, ext), "device_zone": r.device_zone, "device_zone_basis": r.device_zone_basis,
                    "examiner_zone": r.examiner_zone, "report_version": r.report_version, "form": r.form,
                    "report_filename": os.path.basename((r.report_path or "").replace("\\", "/")) or None,
                    "report_label": from_report.get(ext),
                    "ingested_at": T.iso(r.ingested_at),
                    "counts": {"messages": int(r.messages), "calls": int(r.calls), "emails": int(r.emails),
                               "locations": int(r.locations), "files": int(r.files),
                               "timeline_entries": int(r.timeline_entries),
                               # SMS and MMS records not among the messages (lx-phoneopen; lx-phonecheck D)
                               "texts_apart": int(r.texts_apart or 0)} if counts else None,
                    "capture_state": r.capture_state, "reconciliation": r.reconciliation_state})
    return out


def tag_words(tag: str, owner_name, person_label, confirmed: bool = True) -> str:
    """A phone's short name in rows, sentences and exports (pd-found A): "PH1 · Priya Halloran", the owner's name,
    else the name a person gave the phone, else "PH1 · owner not known". An owner no person has set is a suggestion
    from the phone's own records, so it carries a question mark: "PH1 · Priya Halloran?". The full label stays on the
    phone's page."""
    if owner_name:
        return "%s · %s%s" % (tag, owner_name, "" if confirmed else "?")
    return "%s · %s" % (tag, person_label or "owner not known")


def _device(conn, ext) -> dict:
    from services.phone import identities
    try:
        items = identities.header_items(conn, ext)
    except Exception:  # pragma: no cover - a skeleton without metadata
        items = {}

    def first(*names):
        for n in names:
            v = items.get(n)
            if isinstance(v, (list, tuple)):
                v = v[0] if v else None
            if v:
                return v
        return None
    return {"manufacturer": first("DeviceInfoSelectedManufacturer", "DeviceInfoDetectedManufacturer"),
            "model": first("DeviceInfoSelectedDeviceName", "DeviceInfoDetectedModel"),
            "os": first("DeviceInfoOSType", "DeviceInfoOSVersion"),
            "extraction_start": first("DeviceInfoExtractionStartDateTime")}


def _progress(conn, ext):
    r = conn.execute(text("SELECT * FROM phone_interpretation_progress WHERE extraction_id = :e"), {"e": ext}).first()
    if r is None:
        return None
    return round(float(r.records_done) / float(r.records_total), 3) if r.records_total else None
