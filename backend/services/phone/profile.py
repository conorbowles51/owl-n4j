"""Phone summary, the extraction profile (03 section 7; 07 J-2, J-11, J-15).

``profile`` returns, for one phone of a case, everything the Phone summary shows. Every number is a count over the
read views (``pv_*``) or 01's capture tables at the phone's current reading; nothing is typed in and nothing is
estimated (P-1). Each count carries the address of the screen that lists what it counts, so the page's numbers and
the lists they open agree.

The verdict follows the reconciliation result and the reading state (P-7): ``Read in full`` only when the phone is
read and every document reconciled exactly; ``Partly read`` when capture was incomplete or a document's counts
differ; ``Still reading`` while capture or interpretation runs; ``Failed`` when either failed.
"""
from __future__ import annotations

from urllib.parse import quote

from sqlalchemy import text

from services.phone import labels as L
from services.phone import streams
from services.phone import time_display as T

SELECTION_MEANING = {
    "IsSelectiveExtraction": ("Selective extraction", "The examiner chose which data to extract. Absence of a type may "
                              "mean it was not chosen."),
    "IsPartialData": ("Partial data", "The report says it holds only part of the phone's data."),
    "IsStoppedByUser": ("Stopped by the examiner", "The extraction was stopped before it finished."),
    "IsTriageExtraction": ("Triage extraction", "A quick extraction of selected data, made to decide what to look at "
                           "first."),
}
LEVEL_WORDS = {"reviewed": "Interpreted", "applied_unconfirmed": "Mapped by the system, not yet confirmed",
               "generic": "Read generically", "captured_only": "Held, not yet read"}
SIGNALS = (("messages", "pv_comm_event", "sort_instant", "kind = 'message'"),
           ("calls", "pv_comm_event", "sort_instant", "kind = 'call'"),
           ("emails", "pv_comm_event", "sort_instant", "kind = 'email'"),
           ("locations", "pv_location_point", "instant", "true"),
           ("timeline entries", "pv_timeline_entry", "instant", "true"))
TOP_PEOPLE = 10
BUSIEST_WEEKS = 5


class NotFound(LookupError):
    pass


# Every table a profile() answer is built from, reduced to a cheap aggregate. A row here must move whenever a change
# to that table could change profile()'s output for the phone; generation-scoped capture tables (phone_record_summaries,
# pv_comm_event, phone_time_values, phone_extraction_documents) are covered by the interpretation state's generation and
# interpreted_at, person decisions (owner, zone applied, reading confirms, reconciliation accepts, identity links,
# value corrections) by the case's adjudications, and names shown on labels by case_profiles, phone_identities and the
# two link tables.
_STAMP_READS = (
    ("interpretation", "SELECT generation, interpreted_at, updated_at FROM phone_interpretation_state "
                       "WHERE extraction_id = CAST(:e AS uuid)"),
    ("zone_setting", "SELECT time_zone, updated_at FROM case_display_settings WHERE case_id = :c"),
    ("case_device_zones", "SELECT count(*), min(device_zone), max(device_zone) FROM pv_extraction "
                          "WHERE case_id = :c AND standing = 'active'"),
    ("adjudications", "SELECT count(*), max(created_at) FROM adjudications WHERE case_id = :c"),
    ("workspace_links", "SELECT count(*), max(created_at) FROM workspace_entry_links WHERE case_id = :c"),
    ("dossier_links", "SELECT count(*), max(created_at) FROM dossier_links WHERE case_id = :c"),
    ("people", "SELECT count(*), max(updated_at) FROM case_profiles WHERE case_id = :c"),
    ("identities", "SELECT count(*), max(updated_at) FROM phone_identities WHERE case_id = :c"),
    ("reconciliations", "SELECT count(*), max(ran_at) FROM phone_reconciliations WHERE extraction_id = CAST(:e AS uuid)"),
    ("files", "SELECT count(*), max(verified_at) FROM phone_files WHERE extraction_id = CAST(:e AS uuid)"),
    # the overview names the production folder the report arrived in (lx-phoneopen A): a rename or move shows at once
    ("folders", "SELECT count(*), max(updated_at) FROM evidence_folders WHERE case_id = :c"),
    ("registry_flags", "SELECT count(*), max(raised_at), count(*) FILTER (WHERE state = 'mapping_needed') "
                       "FROM phone_schema_flags"),
)


def owner_choices(cands, shown) -> list[dict]:
    """One owner choice per number. A number read from the device information (tier 1) and also counted in the
    phone's accounts and sent messages (tier 2) has a row for each tier; listed as two choices with the same text,
    the person cannot tell them apart. ``in_device_info`` says it was in the device information; ``occurrences``
    counts the sightings in accounts and sent messages (tier 2); ``tier`` is the best tier."""
    out: dict = {}
    for c in cands:
        key = c["identity_key"]
        if c["candidate_kind"] != "number" or not key:
            continue
        o = out.setdefault(key, {"identity_key": key, "text": shown.get(key) or key, "tier": c["tier"],
                                 "occurrences": 0, "in_device_info": False, "basis": c["basis"]})
        if c["tier"] == 1:
            o["in_device_info"] = True
        else:
            o["occurrences"] += int(c["occurrences"] or 0)
        if c["tier"] is not None and (o["tier"] is None or c["tier"] < o["tier"]):
            o["tier"], o["basis"] = c["tier"], c["basis"]
    return list(out.values())


def change_stamp(conn, case_id, extraction_id) -> str:
    """A short opaque value that changes whenever ``profile`` could answer differently for this phone, from aggregate
    reads that cost a few milliseconds together. Raises ``NotFound`` for a phone not in the case, as ``profile``
    does. Serves the summary route's ETag, so a poller pays for the full build only when something changed."""
    import hashlib
    ext = str(extraction_id)
    x = conn.execute(text("SELECT * FROM pv_extraction WHERE case_id = :c AND extraction_id = CAST(:e AS uuid)"),
                     {"c": case_id, "e": ext}).first()
    if x is None:
        raise NotFound(ext)
    from services.phone import view_zone
    parts = [repr(tuple(x)), "own_zone=%s" % (view_zone.active_own_zone(conn, case_id) or "")]
    for _, sql in _STAMP_READS:
        parts.append(repr([tuple(r) for r in conn.execute(text(sql), {"c": case_id, "e": ext})]))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:32]


def _verdict_word(x) -> str:
    if x.state == "failed":
        return "Failed"
    if x.state in ("capturing", "interpreting", "building_views"):
        return "Still reading"
    if x.state == "partial" or x.reconciliation_state == "failed":
        return "Partly read"
    if x.state == "replaced":
        return "Replaced"
    if x.reconciliation_state != "exact":  # no reconciliation on record: read, but not shown to be whole (P-7)
        return "Read, counts not checked"
    return "Read in full"


def _flag_words(value):
    if value is None:
        return "not stated"
    if isinstance(value, list):
        return "the report's sections disagree: " + ", ".join("not stated" if v is None else str(v) for v in value)
    return str(value)


HELD_SHOWN = 500
MEASURE_WORDS = {"elements": "elements", "attributes": "attributes", "attr_hash": "attribute values",
                 "texts": "texts", "text_chars": "characters of text", "text_hash": "text values",
                 "bad_tails": "pieces of text between elements", "rows_unreached": "stored rows no element reaches"}


def _path_words(path):
    return " / ".join(str(path or "").split("/")[-3:])


ROW_KIND_WORDS = (("r", "record", "records"), ("f", "file", "files"), ("x", "extra-information entry",
                                                                         "extra-information entries"))
TOTAL_WORDS = {"elements": "elements", "texts": "texts", "text_chars": "characters of text",
               "text_bytes": "bytes of text", "nonws_texts": "texts with words", "comments": "comments",
               "processing_instructions": "processing instructions", "tagged_files": "tagged files",
               "models_top": "top-level records", "models_nested": "nested records", "max_depth": "deepest nesting",
               "longest_text_chars": "longest text (characters)", "distinct_paths": "distinct element paths",
               "distinct_path_attributes": "distinct attribute paths", "values": "values",
               "attributes": "attributes", "bad_tails": "pieces of text between elements"}


def _n(v):
    return "{:,}".format(v) if isinstance(v, int) and not isinstance(v, bool) else str(v)


def _kinds_words(d):
    return ", ".join("%s %s" % (_n(int(d.get(k) or 0)), one if int(d.get(k) or 0) == 1 else many)
                     for k, one, many in ROW_KIND_WORDS)


def stated_vs_read_words(what, stated, read) -> str:
    """One line of "Did it arrive whole" in words. ``rows`` is Loupe's own tally of the rows it stored and reached
    again from the report (the report states no such count); whitespace-only text between elements is layout, kept
    as nothing by design (01 section 5.3), so the report having more of it than Loupe kept is not a loss."""
    if what == "rows" and isinstance(read, dict):
        stored, reached = read.get("stored") or {}, read.get("consumed") or {}
        line = "Rows Loupe stored from this document: %s" % _kinds_words(stored)
        if all(int(stored.get(k) or 0) == int(reached.get(k) or 0) for k, _, _ in ROW_KIND_WORDS):
            return line + "; every one is reached again from the report."
        return line + "; reached again from the report: %s." % _kinds_words(reached)
    if (what == "ws_only_texts" and isinstance(stated, int) and isinstance(read, int) and stated > read):
        gap = stated - read
        return ("Whitespace-only text: the report has %s, Loupe kept %s; the other %s %s layout between elements, "
                "kept as nothing by design." % (_n(stated), _n(read), _n(gap), "is" if gap == 1 else "are"))
    label = TOTAL_WORDS.get(what, "whitespace-only texts" if what == "ws_only_texts" else what)
    if isinstance(stated, dict) or isinstance(read, dict):
        def flat(v):
            return ("nothing" if v is None else ", ".join("%s %s" % (k, _n(x)) for k, x in sorted(v.items()))
                    if isinstance(v, dict) else _n(v))
        return "%s: the report states %s; Loupe read %s." % (label[:1].upper() + label[1:], flat(stated), flat(read))
    return "%s: the report states %s, Loupe read %s." % (label[:1].upper() + label[1:],
                                                        "nothing" if stated is None else _n(stated),
                                                        "none" if read is None else _n(read))


def held_view(conn, extraction_id) -> list:
    """Documents held by the check (01 section 8.4, 07 J-1), each with every difference up to ``HELD_SHOWN`` and the
    true total, and the acceptance on record if a person accepted them."""
    from services.phone import corrections
    out = []
    for h in corrections.held_reconciliations(conn, extraction_id):
        diffs = h["differences"]
        out.append({"document_index": h["document_index"], "document": h["document"],
                    "difference_count": h["difference_count"], "accepted": h["accepted"],
                    # a hash measure (attribute or text values) carries fingerprints, not counts: it is shown as
                    # "differs" with no numbers, never as a number
                    "differences": [{"where": _path_words(d.get("path")), "measure": d.get("measure"),
                                     "what": MEASURE_WORDS.get(d.get("measure"), d.get("measure")),
                                     "attribute": d.get("attribute"), "stated": _count(d.get("source")),
                                     "read": _count(d.get("captured"))} for d in diffs[:HELD_SHOWN]],
                    "shown": min(len(diffs), HELD_SHOWN)})
    return out


def _count(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def held_sentence(held) -> str:
    """07 J-1: "Held: the report lists 1,204 call records; 1,198 were read. See which." The first difference is
    named; the rest are counted."""
    open_ = [h for h in held if h["accepted"] is None]
    total = sum(h["difference_count"] for h in open_)
    counted = [d for h in open_ for d in h["differences"]]
    first = next((d for d in counted if d["stated"] is not None and d["read"] is not None), None)
    if first is None and counted:
        d = counted[0]
        words = "Held: the %s at %s differ from what the report states." % (d["what"], d["where"])
    elif first is None:
        return "Held: the report does not match its own counts."
    else:
        words = "Held: the report lists %s %s at %s; %s %s read." % (
            "{:,}".format(first["stated"]), first["what"], first["where"], "{:,}".format(first["read"]),
            "was" if first["read"] == 1 else "were")
    if total > 1:
        words += " %s more %s." % ("{:,}".format(total - 1), "difference" if total == 2 else "differences")
    return words


def profile(conn, case_id, extraction_id) -> dict:
    from services.phone import coverage, identities, records, readings, registry
    ext = str(extraction_id)
    x = conn.execute(text("SELECT * FROM pv_extraction WHERE case_id = :c AND extraction_id = CAST(:e AS uuid)"),
                     {"c": case_id, "e": ext}).first()
    if x is None:
        raise NotFound(ext)
    # one label context for the whole summary: each one reads the owner of every phone of the case
    ctx = L.LabelContext(conn, case_id)
    # the phone without its list counts: the summary counts the same things below and fills them in
    phone = next(p for p in records.phones(conn, case_id, ext, ctx=ctx, counts=False) if p["extraction_id"] == ext)
    zone = streams.case_zone(conn, case_id)
    zname = zone["name"]
    zone["display_name"] = T.zone_name(zname)
    base = "/cases/%s" % case_id
    conv = "%s/phones/%s/records/conversations" % (base, ext)
    gen = conn.execute(text("SELECT generation FROM phone_interpretation_state WHERE extraction_id = CAST(:e AS uuid)"),
                       {"e": ext}).scalar()

    # ---- data periods and the verdict --------------------------------------------------------------------------
    periods, spans = [], []
    for name, view, col, cond in SIGNALS:
        r = conn.execute(text("SELECT count(*) AS n, count(%s) AS dated, min(%s) AS f, max(%s) AS l FROM %s WHERE "
                              "case_id = :c AND extraction_id = CAST(:e AS uuid) AND %s" % (col, col, col, view, cond)),
                           {"c": case_id, "e": ext}).one()
        periods.append({"signal": name, "records": int(r.n), "dated": int(r.dated), "first_instant": T.iso(r.f),
                        "last_instant": T.iso(r.l),
                        "first_words": None, "last_words": None})
        spans.append((r.f, r.l))
    from services.phone import phone_setup
    decided = phone_setup.zone_decided_instants(conn, case_id, [at for span in spans for at in span])
    for period, (first, last) in zip(periods, spans):
        for key, at in (("first_words", first), ("last_words", last)):
            if at:
                period[key] = T.format_decided(at, zname, T.ZONE_BASES[0] if at in decided else None)
    span = conn.execute(text("SELECT min(first_instant), max(first_instant) FROM phone_record_summaries WHERE "
                             "extraction_id = CAST(:e AS uuid) AND generation = :g AND has_time"), {"e": ext, "g": gen}).one()
    from services.phone.filters import StreamFilter

    # busiest weeks (03 section 7.3 triage block): Monday-to-Sunday weeks in the display zone, each count the one its
    # Conversations link lists (dated rows only, copies collapsed); the candidates are the weeks with the most rows
    from datetime import timedelta
    week_bounds = []
    for (wk,) in conn.execute(text(
            "SELECT date_trunc('week', (CASE WHEN sort_instant < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN sort_instant >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE sort_instant AT TIME ZONE :z END))::date AS w FROM pv_comm_event WHERE "
            "case_id = :c AND extraction_id = CAST(:e AS uuid) AND sort_instant IS NOT NULL GROUP BY 1 ORDER BY count(*) DESC, 1 "
            "LIMIT :n"), {"c": case_id, "e": ext, "z": "UTC" if T.is_utc(zname) else zname, "n": BUSIEST_WEEKS * 2}):
        last = wk + timedelta(days=6)
        start, end = T.day_bounds(wk, zname)[0], T.day_bounds(last, zname)[1] - timedelta(milliseconds=1)
        week_bounds.append((wk, last, start.isoformat(), end.isoformat()))
    # the counts the linked Conversations lists show (same filter, copies collapsed), read together
    listed = streams.shown_counts(conn, StreamFilter.model_validate({"case_id": str(case_id), "phones": [ext]}),
                                  weeks=[(s, e) for _, _, s, e in week_bounds], ctx=ctx)
    # Events whose report names no app (most SMS, MMS and calls) are a row of their own, app null, so the list
    # accounts for every message and call; the Conversations filter takes null as "App not recorded".
    apps = sorted(({"app": a, "events": n} for a, n in listed["apps"].items()),
                  key=lambda r: (r["app"] is None, -r["events"], r["app"] or ""))
    apps = [a for a in apps if a["events"]]
    named_apps = [a for a in apps if a["app"] is not None]
    word = _verdict_word(x)
    # 01's stored count; the captured records counted when it is not stored (live 2 November: stored on all 6
    # active phones and equal to the count of phone_records on each).
    records_total = int(x.record_count) if x.record_count is not None else int(conn.execute(text(
        "SELECT count(*) FROM phone_records WHERE extraction_id = CAST(:e AS uuid)"), {"e": ext}).scalar() or 0)

    def day(v):
        return T.format_day_header(T.day_of(v, zname)) if v else None

    # ---- owner, zone and what needs a decision -----------------------------------------------------------------
    own = identities.owner(conn, extraction_id)
    shown = {r[0]: r[1] for r in conn.execute(text(
        "SELECT identity_key, value_display FROM phone_identities WHERE case_id = :c AND identity_key = ANY(:k)"),
        {"c": case_id, "k": [c["identity_key"] for c in own["candidates"] if c["identity_key"]]})}
    candidates = owner_choices(own["candidates"], shown)
    owner_label = phone["owner"]
    decided = own.get("decided")
    basis = own.get("owner_basis") or (own.get("computed") or {}).get("basis")
    owner_missing = not (owner_label and owner_label.get("identity_key")) and not decided
    if decided:
        owner_words = "Set by a person%s" % ((" on %s" % day(decided.get("at"))) if decided.get("at") else "")
    elif basis in (None, "unidentified"):
        owner_words = "No owner number was found."
    elif "device" in str(basis) or str(basis).startswith("tier1") or (own.get("computed") or {}).get("tier") == 1:
        owner_words = "Read from the device information in the report"
    else:
        owner_words = "Worked out from messages the phone sent"
    open_readings = conn.execute(text(
        "SELECT count(*) FROM phone_mapping_judgements j JOIN phone_interpretation_state s ON s.extraction_id = "
        "j.extraction_id AND s.generation = j.generation WHERE j.case_id = :c AND j.extraction_id = CAST(:e AS uuid) AND "
        "j.status = 'open' AND j.records_touched > 0"), {"c": case_id, "e": ext}).scalar() or 0
    needs = []
    if owner_missing:
        needs.append({"kind": "owner", "words": "No owner number was found. Person-level views stay off until an owner "
                      "is set. Set the owner.", "link": "%s/phones/%s#set-owner" % (base, ext)})
    if not x.device_zone:
        needs.append({"kind": "zone", "words": "This phone did not record its time zone. Times show in the case zone "
                      "(%s)." % zone["display_name"], "link": "%s/phones/%s#set-zone" % (base, ext)})
    no_offset = conn.execute(text(
        "SELECT count(*) FROM phone_time_values t JOIN phone_interpretation_state s ON s.extraction_id = t.extraction_id "
        "AND s.generation = t.generation WHERE t.case_id = :c AND t.extraction_id = CAST(:e AS uuid) AND t.effective_instant "
        "IS NULL AND t.local_wall_time IS NOT NULL"), {"c": case_id, "e": ext}).scalar() or 0
    if no_offset:
        needs.append({"kind": "offsetless", "words": "%s %s written with no offset, so %s no place in time until a "
                      "zone is applied." % ("{:,}".format(no_offset), "time was" if no_offset == 1 else "times were",
                                            "it has" if no_offset == 1 else "they have"),
                      "link": "%s/phones/%s#set-offsetless" % (base, ext)})
    held = held_view(conn, extraction_id) if x.reconciliation_state == "failed" else []
    if any(h["accepted"] is None for h in held):
        needs.append({"kind": "reconciliation", "words": held_sentence(held), "link": None})
    if open_readings:
        needs.append({"kind": "readings", "words": "%s %s of how the system read this phone %s a person's check."
                      % ("{:,}".format(open_readings), "reading" if open_readings == 1 else "readings",
                         "needs" if open_readings == 1 else "need"), "link": "%s/phone-review" % base})

    from services.phone import setup_guide
    needs = [setup_guide.explain(n, zone["display_name"]) for n in needs]
    n_needs = len(needs)
    sentence = "%s: %s records" % (word, "{:,}".format(records_total))
    if span[0] and span[1]:
        sentence += ", %s to %s" % (day(span[0]), day(span[1]))
    sentence += ", %d %s." % (len(named_apps), "app" if len(named_apps) == 1 else "apps")
    n_person = setup_guide.needs_person(needs)
    sentence += (" Nothing waits for an investigator." if not n_person else " 1 thing waits for an investigator."
                 if n_person == 1 else " %s things wait for an investigator." % "{:,}".format(n_person))

    # ---- report, selection, completeness ------------------------------------------------------------------------
    sel = coverage.selection(conn, extraction_id)
    selection = [{"flag": k, "name": SELECTION_MEANING[k][0], "verbatim": _flag_words(sel.get(k)),
                  "meaning": SELECTION_MEANING[k][1] if sel.get(k) not in (None, "False", "false") else None}
                 for k in coverage.SELECTION_FLAGS]
    recon = []
    for r in conn.execute(text(
            "SELECT DISTINCT ON (document_index) document_index, result, source_totals, captured_totals, "
            "difference_count FROM phone_reconciliations WHERE extraction_id = CAST(:e AS uuid) ORDER BY document_index, "
            "ran_at DESC"), {"e": ext}):
        src, got = r.source_totals or {}, r.captured_totals or {}
        recon.append({"document_index": r.document_index, "result": r.result, "differences": int(r.difference_count or 0),
                      "stated_vs_read": [{"what": k, "stated": src.get(k), "read": got.get(k),
                                          "words": stated_vs_read_words(k, src.get(k), got.get(k))}
                                         for k in sorted(set(src) | set(got)) if src.get(k) != got.get(k)]})

    # ---- files, deleted, coverage --------------------------------------------------------------------------------
    # one read of the phone's files for the three figures (each was a read of its every file)
    files_total, by_cat, verification = 0, {}, {}
    for c, v, n in conn.execute(text(
            "SELECT category, verification, count(*) FROM pv_file WHERE extraction_id = CAST(:e AS uuid) GROUP BY 1, 2"),
            {"e": ext}):
        files_total += int(n)
        by_cat[c or "not recorded"] = by_cat.get(c or "not recorded", 0) + int(n)
        verification[v or "not checked"] = verification.get(v or "not checked", 0) + int(n)
    # largest first, as the page lists them
    by_cat = dict(sorted(by_cat.items(), key=lambda kv: -kv[1]))
    verification = dict(sorted(verification.items(), key=lambda kv: -kv[1]))
    # the phone list's counts (records.COUNTS_SQL), from the same counts made here
    by_signal = {p["signal"]: p["records"] for p in periods}
    phone["counts"] = {"messages": by_signal["messages"], "calls": by_signal["calls"], "emails": by_signal["emails"],
                       "locations": by_signal["locations"], "files": files_total,
                       "timeline_entries": by_signal["timeline entries"],
                       "texts_apart": int(conn.execute(text(
                           "SELECT %s FROM pv_extraction x WHERE x.case_id = :c AND x.extraction_id = CAST(:e AS uuid)"
                           % records.TEXTS_APART_SQL), {"c": case_id, "e": ext}).scalar() or 0)}
    deleted = []
    for r in conn.execute(text(
            "SELECT model_type, count(*) FILTER (WHERE deleted_state = 'Intact') AS intact, count(*) FILTER (WHERE "
            "deleted_state = 'Deleted') AS deleted, count(*) FILTER (WHERE deleted_state = 'Trash') AS trash, count(*) "
            "FILTER (WHERE deleted_state IS NULL OR deleted_state NOT IN ('Intact', 'Deleted', 'Trash')) AS unknown "
            "FROM phone_record_summaries WHERE extraction_id = CAST(:e AS uuid) AND generation = :g AND is_top_level GROUP BY 1 "
            "HAVING count(*) FILTER (WHERE deleted_state IN ('Deleted', 'Trash')) > 0 ORDER BY 3 DESC, 1"),
            {"e": ext, "g": gen}):
        deleted.append({"model_type": r.model_type, "intact": int(r.intact), "deleted": int(r.deleted),
                        "trash": int(r.trash), "unknown": int(r.unknown)})
    comm_deleted = listed["deleted"]
    # records standing on their own, records held inside another record, and the copies from another source among
    # those (02 decision 39): three figures, each opening its own list (03 section 7.5), so a nested type has a row too
    cov = {}
    for r in conn.execute(text(
            "SELECT model_type, is_top_level, interpretation_level, count(*) AS n, count(*) FILTER (WHERE "
            "'related_copy' = ANY(flags)) AS copies FROM phone_record_summaries WHERE extraction_id = CAST(:e AS uuid) AND "
            "generation = :g GROUP BY 1, 2, 3"), {"e": ext, "g": gen}):
        t = cov.setdefault(r.model_type, {"model_type": r.model_type, "records": 0, "nested": 0, "copies": 0,
                                          "levels": {}, "nested_levels": {}})
        level = r.interpretation_level or "captured_only"
        t["copies"] += int(r.copies)
        if r.is_top_level:
            t["records"] += int(r.n)
            t["levels"][level] = int(r.n)
        else:
            t["nested"] += int(r.n)
            t["nested_levels"][level] = int(r.n)
    coverage_rows = []
    for t in sorted(cov.values(), key=lambda t: (-t["records"], -t["nested"], t["model_type"])):
        levels = t["levels"] or t.pop("nested_levels")
        t.pop("nested_levels", None)
        main = max(levels.items(), key=lambda kv: kv[1])[0]
        coverage_rows.append({**t, "levels": levels, "level": main, "level_words": LEVEL_WORDS.get(main, main)})

    # ---- months, people, continue -------------------------------------------------------------------------------
    months = {}
    for m, k, n in conn.execute(text(
            "SELECT to_char((CASE WHEN sort_instant < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN sort_instant >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE sort_instant AT TIME ZONE :z END), 'YYYY-MM') AS m, kind, count(*) FROM pv_comm_event WHERE "
            "case_id = :c AND extraction_id = CAST(:e AS uuid) AND sort_instant IS NOT NULL GROUP BY 1, 2"),
            {"c": case_id, "e": ext, "z": "UTC" if T.is_utc(zname) else zname}):
        months.setdefault(m, {"month": m, "messages": 0, "calls": 0, "other": 0})
        months[m]["messages" if k == "message" else "calls" if k == "call" else "other"] += int(n)
    month_rows = []
    if months:
        keys = sorted(months)
        y, mo = int(keys[0][:4]), int(keys[0][5:7])
        while "%04d-%02d" % (y, mo) <= keys[-1]:
            k = "%04d-%02d" % (y, mo)
            month_rows.append(months.get(k, {"month": k, "messages": 0, "calls": 0, "other": 0}))
            y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    week_rows = [{"week": wk.isoformat(), "last_day": last.isoformat(), "events": n,
                  "words": "Week of %s" % T.format_day_header(wk),
                  "link": "%s?from=%s&to=%s&notime=0" % (conv, wk.isoformat(), last.isoformat())}
                 for (wk, last, _, _), n in zip(week_bounds, listed["weeks"])]
    week_rows = sorted(week_rows, key=lambda w: (-w["events"], w["week"]))[:BUSIEST_WEEKS]
    # Only the first few people are shown, so only they are labelled (labelling every one of a phone's thousands of
    # people cost seconds). The owner's keys are left out of the list, so as many more are labelled; when owners
    # still crowd the labelled ones, every person is labelled, as before.
    pf = StreamFilter.model_validate({"case_id": str(case_id), "phones": [ext]})
    people = streams.participant_list(conn, pf, labels_for=TOP_PEOPLE + len(own.get("owner_identity_keys") or []) + 1,
                                      ctx=ctx)

    def top_of(items):
        return [p for p in items if not p["label"].get("unlabelled") and not p["label"].get("is_owner")][:TOP_PEOPLE]
    top = top_of(people["items"])
    if len(top) < TOP_PEOPLE and any(p["label"].get("unlabelled") for p in people["items"]):
        top = top_of(streams.participant_list(conn, pf, ctx=ctx)["items"])
    top_rows = [{"label": p["label"], "text": L.label_text(p["label"]), "events": p["events"],
                 "link": "%s?tab=people&people=%s" % (conv, quote(p["label"]["identity_key"], safe="")) if p["label"].get("identity_key")
                 else None} for p in top]

    suggestions = []
    if comm_deleted:
        suggestions.append({"words": "Look at the %s deleted messages and calls" % "{:,}".format(comm_deleted),
                            "link": "%s?deleted=only" % conv})
    if top_rows and top_rows[0]["link"]:
        suggestions.append({"words": "Read the conversations with %s, the most frequent contact" % top_rows[0]["text"],
                            "link": top_rows[0]["link"]})
    if open_readings:
        suggestions.append({"words": "Check how the system read this phone", "link": "%s/phone-review" % base})

    from datetime import date
    for m in month_rows:
        first_day = date.fromisoformat(m["month"] + "-01")
        last_day = (first_day + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        m["link"] = "%s?from=%s&to=%s&notime=0" % (conv, first_day.isoformat(), last_day.isoformat())
    return {
        "phone": phone,
        "verdict": {"word": word, "sentence": sentence, "records": records_total, "apps": len(named_apps),
                    "first_day": day(span[0]), "last_day": day(span[1]), "needs_decision": n_needs},
        "owner": {"label": owner_label, "basis": basis, "words": owner_words, "missing": owner_missing,
                  "decided": bool(decided), "keys": list(own.get("owner_identity_keys") or []),
                  "candidates": candidates},
        "zone": {"device_zone": x.device_zone, "basis": x.device_zone_basis, "case_zone": zone["display_name"]},
        "report": {"filename": phone.get("report_filename"), "form": x.form, "report_version": x.report_version,
                   "producer": x.producer, "extraction_type": x.extraction_type, "container_name": x.container_name,
                   "container_sha256": x.container_sha256, "report_sha256": x.report_sha256,
                   "extraction_start": phone["device"].get("extraction_start"), "ingested_at": T.iso(x.ingested_at)},
        "selection": selection,
        "completeness": {"reconciliation": x.reconciliation_state, "state": x.state, "documents": recon,
                         "held": held},
        "files": {"total": int(files_total or 0), "by_category": by_cat, "verification": verification,
                  "link": "%s/phones/%s/records/media" % (base, ext)},
        "deleted": {"comm_events": int(comm_deleted), "link": "%s?deleted=only" % conv, "by_type": deleted},
        "coverage": coverage_rows,
        "mapping_backlog": registry.mapping_backlog(conn, ext),
        "data_periods": periods,
        "months": month_rows,
        "busiest_weeks": week_rows,
        "apps": apps,
        "top_people": top_rows,
        "needs": needs,
        "needs_person": setup_guide.needs_person(needs),
        "where_to_start": suggestions,
        "zone_name": zname,
        "links": {"conversations": conv, "review": "%s/phone-review" % base},
    }


CONFIRM_DECISIONS = ("confirm_phone_reading", "correct_phone_reading", "confirm_phone_result", "reject_phone_result",
                     "correct_phone_value", "accept_phone_reconciliation_difference")
LINK_DECISIONS = ("link_phone_identity", "unlink_phone_identity")


def since_last_looked(conn, case_id, extraction_id, since, user_id) -> dict:
    """Since you last looked (03 section 7.3, 07 J-15 step 3): counts per change kind in this case after ``since``
    (the viewer's last visit to this Phone summary, kept in their browser): new phones, Replace, re-readings, and
    colleagues' confirmations and links. Each count is a count of rows in the table that records that change; the
    viewer's own changes are not counted as colleagues'."""
    p = {"c": str(case_id), "s": since, "u": str(user_id) if user_id else None, "e": str(extraction_id)}
    one = lambda sql: int(conn.execute(text(sql), p).scalar() or 0)  # noqa: E731
    phone_types = ("phone_record", "phone_thread", "phone_file", "phone_identity", "phone_extraction",
                   "phone_selection", "phone_view", "phone_analysis")
    p["t"] = list(phone_types)
    counts = {
        "new_phones": one("SELECT count(*) FROM phone_extractions WHERE case_id = CAST(:c AS uuid) AND created_at > :s "
                          "AND standing <> 'superseded' AND supersedes_id IS NULL"),
        "replaced": one("SELECT count(*) FROM phone_extractions WHERE case_id = CAST(:c AS uuid) AND superseded_at > :s"),
        "re_readings": one("SELECT count(*) FROM phone_interpretation_state s JOIN phone_extractions e ON e.id = "
                           "s.extraction_id WHERE e.case_id = CAST(:c AS uuid) AND s.generation > 1 AND "
                           "s.interpreted_at > :s"),
        "confirmations": one("SELECT count(*) FROM adjudications WHERE case_id = CAST(:c AS uuid) AND created_at > :s "
                             "AND decision IN (%s) AND actor_user_id IS DISTINCT FROM CAST(:u AS uuid)"
                             % ", ".join("'%s'" % d for d in CONFIRM_DECISIONS)),
        "links": one("SELECT (SELECT count(*) FROM adjudications WHERE case_id = CAST(:c AS uuid) AND created_at > :s "
                     "AND decision IN (%s) AND actor_user_id IS DISTINCT "
                     "FROM CAST(:u AS uuid)) + (SELECT count(*) FROM workspace_entry_links WHERE case_id = "
                     "CAST(:c AS uuid) AND created_at > :s AND target_type = ANY(:t) AND created_by_user_id IS DISTINCT "
                     "FROM CAST(:u AS uuid)) + (SELECT count(*) FROM dossier_links WHERE case_id = CAST(:c AS uuid) AND "
                     "created_at > :s AND target_type = ANY(:t) AND created_by_user_id IS DISTINCT FROM "
                     "CAST(:u AS uuid))" % ", ".join("'%s'" % d for d in LINK_DECISIONS)),
        "this_phone_read_again": one("SELECT count(*) FROM phone_interpretation_state WHERE extraction_id = "
                                     "CAST(:e AS uuid) AND generation > 1 AND interpreted_at > :s") > 0,
    }
    words = {"new_phones": ("new phone", "new phones"), "replaced": ("phone replaced", "phones replaced"),
             "re_readings": ("phone read again", "phones read again"),
             "confirmations": ("confirmation or correction by a colleague", "confirmations or corrections by colleagues"),
             "links": ("link added by a colleague", "links added by colleagues")}
    lines = ["%s %s" % ("{:,}".format(counts[k]), w[0] if counts[k] == 1 else w[1]) for k, w in words.items()]
    return {"since": T.iso(since) if hasattr(since, "isoformat") else since, "counts": counts, "lines": lines,
            "nothing": not any(counts[k] for k in words)}


def profile_sections(p: dict) -> list:
    """The Phone summary as ``[(heading, [lines])]`` for Export profile as PDF (03 section 7.3): the page's own
    sentences and counts, in the page's order. Nothing is recomputed here; every number is the profile's."""
    n = lambda v: "{:,}".format(int(v or 0))  # noqa: E731
    lab = lambda x: L.label_text(x) if x else "not found"  # noqa: E731
    out = [("Verdict", [p["verdict"]["sentence"]])]
    out.append(("Needs a decision", [x["words"] for x in p["needs"]] or ["Nothing needs a decision on this phone."]))
    held = (p.get("completeness") or {}).get("held") or []
    for h in held:
        acc = h.get("accepted")
        out[-1][1].append("%s: %s %s found by the check%s." % (
            h.get("document") or "Document %d" % (h["document_index"] + 1), n(h["difference_count"]),
            "difference" if h["difference_count"] == 1 else "differences",
            ", accepted by %s: %s" % (acc.get("by") or "a person", acc.get("reason") or "") if acc else ", held"))
    out.append(("Coverage by month", ["%s: %s messages, %s calls%s" % (m["month"], n(m["messages"]), n(m["calls"]),
                                                                       ", %s other" % n(m["other"]) if m["other"] else "")
                                      for m in p["months"]] or ["No dated messages or calls on this phone."]))
    out.append(("Busiest weeks", ["%s: %s messages and calls" % (w["words"], n(w["events"]))
                                  for w in p.get("busiest_weeks") or []] or ["No dated messages or calls."]))
    out.append(("Top people by contact", ["%s: %s messages and calls" % (t["text"], n(t["events"]))
                                          for t in p["top_people"]] or ["No other person on this phone."]))
    out.append(("Apps", ["%s: %s" % (a["app"] or "App not recorded", n(a["events"])) for a in p["apps"]] or ["No app recorded."]))
    out.append(("Whose phone", ["Owner: %s (%s)" % (lab(p["owner"]["label"]), p["owner"]["words"])]))
    r = p["report"]
    out.append(("Device and report", [
        "Report %s, %s, version %s" % (r["filename"] or "not recorded", r["form"] or "form not recorded",
                                        r["report_version"] or "not recorded"),
        "Made by %s%s" % (r["producer"] or "a tool the report does not name",
                          ", %s extraction" % r["extraction_type"] if r["extraction_type"] else ""),
        "SHA-256 of what was received: %s" % (r["container_sha256"] or "not recorded")]))
    out.append(("What the production says it contains", ["%s: %s%s" % (s["name"], s["verbatim"],
                                                                       ". %s" % s["meaning"] if s["meaning"] else "")
                                                         for s in p["selection"]]))
    c = p["completeness"]
    whole = ("Every part of the report matches its own counts." if c["reconciliation"] == "exact" else
             "Part of the report does not match its own counts." if c["reconciliation"] == "failed" else
             "The report's counts have not been checked yet.")
    out.append(("Did it arrive whole", [whole] + [x.get("words") or stated_vs_read_words(x["what"], x["stated"],
                                                                                           x["read"])
                                                  for d in c["documents"] for x in d["stated_vs_read"]]))
    f = p["files"]
    out.append(("Files", ["%s files" % n(f["total"])] + ["%s: %s" % (k, n(v)) for k, v in f["by_category"].items()]
                + ["Checked %s: %s" % (k, n(v)) for k, v in f["verification"].items()]))
    out.append(("Deleted and recovered", ["%s deleted messages and calls" % n(p["deleted"]["comm_events"])] +
                ["%s: %s deleted, %s in the trash" % (d["model_type"], n(d["deleted"]), n(d["trash"]))
                 for d in p["deleted"]["by_type"]]))
    def read_line(t):
        inside = ", %s inside other records" % n(t["nested"]) if t.get("nested") else ""
        copies = " (%s copies from another source)" % n(t["copies"]) if t.get("copies") else ""
        return "%s: %s records%s%s, %s" % (t["model_type"], n(t["records"]), inside, copies, t["level_words"])
    out.append(("What Loupe reads", [read_line(t) for t in p["coverage"]]))
    out.append(("When there is data", ["%s: %s%s" % (d["signal"], n(d["records"]), ", %s to %s" % (
        d["first_words"], d["last_words"]) if d.get("first_words") else "") for d in p["data_periods"]]))
    return out
