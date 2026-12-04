"""A phone's chronology, day by day: its messages, calls, navigation and places in time order, in the case time zone.

The rows are the Case Timeline phone lens's rows (``timeline_lens``): a communication is the same row as in
Conversations and the lens, and every other entry is one event time of ``pv_timeline_entry``. Only the kinds differ:
the chronology splits navigation out of places and searches, so a person can follow a trip apart from the many
background place records a phone keeps.

Navigation (``NAV_SQL``): trips and destinations looked up, that is a ``Journey`` record, or a search
(``SearchedItem``) whose source is a maps, ride or navigation app. The source is the app named in the record's own
summary ("SearchedItem Waze"). A maps app's own location history is where the phone was, so it stays under Places.
Decisions, reversed by editing ``NAV_APPS`` and ``NAV_MODELS``: the apps and record types listed there. Every
navigation entry would otherwise be under Places or Web and searches; it is counted once either way.

Days are the case time zone's days (``streams.resolve_zone`` with zone mode "case"); a record with no time is listed
apart and counted. That includes a record with no time at all (``_timeless``): it has no timeline entry, so without it
Day would count fewer records of a kind than the phone page does (pd-walk 4 Dec: Web and searches 19 against 22, three
visited pages with no time). A record whose times are none of them when something happened (a cookie's expiry) has a
time, so it is not listed as having none; Day leaves it out as before. Decision, reversed by emptying
``DAY_OTHER_MODELS``: a cookie is under Other records, not Web and searches, as on the phone page, which counts pages
visited, searches typed and bookmarks there (measured 4 Dec: no cookie on live has a time when something happened, so
only cookies with no time reach Day). ``day`` lists every entry of a day, never a part of it: the screen groups runs
of places.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import text

from services.phone import day_words as DW
from services.phone import streams
from services.phone import time_display as T
from services.phone import timeline_lens as TL

COMM_KINDS = ("messages", "calls", "emails")
KINDS = ("messages", "calls", "navigation", "locations", "emails", "media", "web", "apps", "accounts", "device",
         "sensor", "other")
DEFAULT_KINDS = ("messages", "calls", "navigation", "locations")
KIND_WORDS = {"messages": "Messages", "calls": "Calls", "navigation": "Navigation", "locations": "Places",
              "emails": "Emails", "media": "Photos and media", "web": "Web and searches", "apps": "Apps",
              "accounts": "Accounts and contacts", "device": "Device activity", "sensor": "Sensor readings",
              "other": "Other records"}
NAV_APPS = ("maps", "waze", "uber", "lyft", "navig", "sygic", "here we go", "tomtom", "copilot", "citymapper",
            "moovit", "find my")
NAV_MODELS = ("SearchedItem",)
NAV_SQL = ("(t.model_type = 'Journey' OR (t.model_type = ANY(CAST(ARRAY[%s] AS text[])) AND lower(coalesce(t.summary, "
           "'')) ~ '(%s)'))" % (", ".join("'%s'" % m for m in NAV_MODELS), "|".join(NAV_APPS)))
DAY_OTHER_MODELS = ("Cookie",)
DAY_MAX_ROWS = 20000   # a day over this is refused with its count, never cut short


class TooMany(ValueError):
    pass


def _kind_sql():
    return "CASE WHEN %s THEN 'navigation' WHEN t.model_type = ANY(CAST(ARRAY[%s] AS text[])) THEN 'other' ELSE %s END" % (
        NAV_SQL, ", ".join("'%s'" % m for m in DAY_OTHER_MODELS), TL._kind_sql())


def _filter(case_id, phones, kinds) -> TL.TimelineLensFilter:
    lens = [k for k in kinds if k in COMM_KINDS] + [k for k in kinds if k not in COMM_KINDS and k != "navigation"]
    if "navigation" in kinds:
        # navigation entries are drawn from places and searches; the outer query keeps only the kinds chosen
        lens += [k for k in ("locations", "web") if k not in lens]
    return TL.TimelineLensFilter.model_validate({
        "case_id": str(case_id), "phones": [str(p) for p in phones], "lens_kinds": lens, "lane_by": "kind",
        "zone": {"mode": "case"}, "include_no_time": True})


def _timeless(case_id, phones) -> tuple[str, dict]:
    """SQL (the union's shape) of the top-level records with no time recorded and no timeline entry of a part. A
    communication is left to the Conversations rows, which list it with no time already; a record whose part has a
    time (a chat whose messages have one) is there through that part."""
    p = {"tl_case": str(case_id)}
    w = ["s.case_id = CAST(:tl_case AS uuid)", "s.is_top_level", "NOT s.has_time"]
    if phones:
        w.append("s.extraction_id = ANY(CAST(:tl_phones AS uuid[]))")
        p["tl_phones"] = [str(x) for x in phones]
    return ("SELECT t.record_uid AS uid, 'record' AS src, NULL::timestamptz AS instant, %s AS lane FROM (SELECT "
            "s.record_uid, s.case_id, s.extraction_id, s.model_type, s.title AS summary FROM phone_record_summaries s "
            "JOIN phone_interpretation_state st ON st.extraction_id = s.extraction_id AND st.generation = s.generation "
            "JOIN phone_extractions e ON e.id = s.extraction_id AND e.standing = 'active' WHERE %s) t WHERE NOT EXISTS "
            "(SELECT 1 FROM pv_comm_event c WHERE c.record_uid = t.record_uid) AND NOT EXISTS (SELECT 1 FROM "
            "pv_timeline_entry x WHERE x.case_id = t.case_id AND x.extraction_id = t.extraction_id AND "
            "x.root_record_uid = t.record_uid AND (x.is_event_time OR x.instant IS NULL))"
            % (_kind_sql(), " AND ".join(w))), p


def _with_timeless(sql, p, case_id, phones):
    tsql, tp = _timeless(case_id, phones)
    return sql + " UNION ALL " + tsql, dict(p, **tp)


def _zone(conn, f):
    z = streams.resolve_zone(conn, f)
    return z, ("UTC" if T.is_utc(z["name"]) else z["name"])


def _check_kinds(kinds):
    bad = [k for k in kinds if k not in KINDS]
    if bad:
        raise ValueError("Unknown kind: %s." % ", ".join(bad))
    if not kinds:
        raise ValueError("Choose at least one kind of record.")


def days(conn, case_id, phones, kinds=DEFAULT_KINDS) -> dict:
    """Every day of the phones in scope with entries of the chosen kinds, with each kind's count per day, and each
    kind's total over every day (chosen or not), so the screen can say what a kind would add."""
    kinds = list(dict.fromkeys(kinds))
    _check_kinds(kinds)
    every = _filter(case_id, phones, list(KINDS))
    zone, zn = _zone(conn, every)
    sql, p = TL._union(conn, every, zone, other_lane=_kind_sql())
    sql, p = _with_timeless(sql, p, case_id, phones)
    p["zone"] = zn
    rows = conn.execute(text(
        "WITH u AS (%s) SELECT CASE WHEN instant IS NULL THEN NULL ELSE ((CASE WHEN instant < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN instant >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE instant AT TIME ZONE :zone END))::date END AS day,"
        " lane, count(*) AS n FROM u GROUP BY 1, 2" % sql), p).fetchall()
    totals = {k: 0 for k in KINDS}
    by_day, no_time = {}, 0
    for r in rows:
        n = int(r.n)
        totals[r.lane] = totals.get(r.lane, 0) + n
        if r.lane not in kinds:
            continue
        if r.day is None:
            no_time += n
            continue
        d = by_day.setdefault(r.day, {})
        d[r.lane] = d.get(r.lane, 0) + n
    order = sorted(by_day)
    return {
        "case_id": str(case_id), "phones": [str(x) for x in phones],
        "zone": {"name": zone["name"], "label": zone["display_name"], "basis": zone["basis"], "note": zone["note"]},
        "kinds": [{"key": k, "label": KIND_WORDS[k], "count": totals.get(k, 0), "on": k in kinds} for k in KINDS],
        "days": [{"day": d.isoformat(), "header": T.format_day_header(d), "count": sum(by_day[d].values()),
                  "by_kind": by_day[d]} for d in order],
        "total": sum(sum(v.values()) for v in by_day.values()) + no_time, "no_time": no_time,
    }


def _who(row) -> str | None:
    def name(x):
        if not x:
            return None
        return x.get("name") or (x.get("identifier") or {}).get("display")
    frm = name(row.get("from"))
    to = ", ".join(n for n in (name(x) for x in row.get("to") or []) if n)
    if frm and to:
        return "%s → %s" % (frm, to)
    return frm or to or None


def _what(row) -> str:
    if row.get("call"):
        c = row["call"]
        return c.get("words") or "Call"
    return row.get("body") or row.get("subject") or ""


def day(conn, case_id, phones, day_text: str | None, kinds=DEFAULT_KINDS) -> dict:
    """Every entry of one day (``day_text`` an ISO date; None for the records with no time) of the chosen kinds, in
    time order, each with who, what and where, whether it is on the case Timeline, and the day's places for a map."""
    kinds = list(dict.fromkeys(kinds))
    _check_kinds(kinds)
    f = _filter(case_id, phones, kinds)
    zone, zn = _zone(conn, f)
    if day_text:
        d = date.fromisoformat(day_text)
        d0, d1 = T.day_bounds(d, zone["name"])
        ec = ["ev.sort_instant >= CAST(:d0 AS timestamptz)", "ev.sort_instant < CAST(:d1 AS timestamptz)"]
        eo = ["t.instant >= CAST(:d0 AS timestamptz)", "t.instant < CAST(:d1 AS timestamptz)"]
    else:
        d, d0, d1 = None, None, None
        ec, eo = ["ev.sort_instant IS NULL"], ["t.instant IS NULL"]
    sql, p = TL._union(conn, f, zone, ec, eo, other_lane=_kind_sql())
    if d is not None:
        p.update({"d0": d0, "d1": d1})
    else:
        sql, p = _with_timeless(sql, p, case_id, phones)
    p["chosen"] = kinds
    n = conn.execute(text("WITH u AS (%s) SELECT count(*) FROM u WHERE lane = ANY(CAST(:chosen AS text[]))" % sql),
                     p).scalar()
    if n > DAY_MAX_ROWS:
        raise TooMany("This day holds %s records of the kinds chosen, more than the %s one page can show. Choose "
                      "fewer kinds." % ("{:,}".format(n), "{:,}".format(DAY_MAX_ROWS)))
    page = conn.execute(text("WITH u AS (%s) SELECT uid, src, instant, lane FROM u WHERE lane = ANY(CAST(:chosen AS "
                             "text[])) ORDER BY instant, src, uid" % sql), p).fetchall()
    built = _rows(conn, f, zone, page)
    items = []
    for r in page:
        x = built.get(str(r.uid))
        if x is not None:
            items.append(dict(x, kind=r.lane, kind_label=KIND_WORDS.get(r.lane, r.lane)))
    _where(conn, case_id, items)
    _words(conn, case_id, items)
    _on_timeline(conn, case_id, items)
    counts = {}
    for it in items:
        counts[it["kind"]] = counts.get(it["kind"], 0) + 1
    return {
        "case_id": str(case_id), "phones": [str(x) for x in phones], "day": d.isoformat() if d else None,
        "header": T.format_day_header(d) if d else "Records with no time",
        "zone": {"name": zone["name"], "label": zone["display_name"], "basis": zone["basis"], "note": zone["note"],
                 "day_label": T.zone_label(d, zone["name"]) if d else None},
        "counts": counts, "total": len(items), "items": items,
        "places": [{"record_uid": it["record_uid"], "at": it["time"]["instant"], "lat": it["where"]["lat"],
                    "lon": it["where"]["lon"], "radius_m": it["where"]["radius_m"], "kind": it["kind"],
                    "phone": it["phone"]["extraction_id"]}
                   for it in items if it.get("where") and it["where"].get("lat") is not None],
    }


def _rows(conn, f, zone, page) -> dict:
    out = {}
    comm_ids = [r.uid for r in page if r.src == "comm"]
    other_ids = [r.uid for r in page if r.src == "other"]
    sf = TL._stream_filter(f)
    if comm_ids and sf is not None:
        q, ctx = streams._query(conn, sf)
        q.params["ids"] = comm_ids
        found = conn.execute(text("WITH m AS (%s) SELECT * FROM m WHERE event_uid = ANY(CAST(:ids AS uuid[]))"
                                  % q.matched_sql()), q.params).fetchall()
        for r, b in zip(found, streams.build_rows(conn, ctx, found, zone["name"], sf)):
            who_words, what_words = DW.comm_words(b)
            out[str(r.event_uid)] = {
                "who_words": who_words, "what_words": what_words,
                "uid": str(r.event_uid), "record_uid": b["record_uid"], "source": "comm", "phone": b["phone"],
                "time": b["time"], "app": b.get("app"), "direction": b.get("direction"), "who": _who(b),
                "what": _what(b), "thread": b.get("thread"), "attachments": len(b.get("attachments") or []),
                "deleted": "deleted" in (b.get("flags") or []), "model_type": None, "where": None}
    if other_ids:
        from services.phone import phone_setup, readings
        names = readings.phone_labels(conn, f.case_id)
        found = conn.execute(text(
            "SELECT t.entry_uid, t.record_uid, t.extraction_id, t.model_type, t.summary, t.instant, t.field_path, "
            "t.field_meaning, t.deleted_state FROM pv_timeline_entry t WHERE t.case_id = :c AND t.entry_uid = "
            "ANY(CAST(:ids AS uuid[]))"), {"c": f.case_id, "ids": other_ids}).fetchall()
        decided = phone_setup.zone_decided_times(conn, f.case_id, [r.record_uid for r in found])
        for r in found:
            ext = str(r.extraction_id)
            out[str(r.entry_uid)] = {
                "uid": str(r.entry_uid), "record_uid": str(r.record_uid), "source": "other",
                "phone": {"extraction_id": ext, "label": names.get(ext, "A phone")},
                "time": T.time_block(r.instant, zone["name"], offset_present=r.instant is not None,
                                     time_field=r.field_path,
                                     zone_decided=(str(r.record_uid), r.field_path) in decided),
                "app": None, "direction": None, "who": None, "what": r.summary or r.model_type,
                "time_meaning": r.field_meaning, "thread": None, "attachments": 0, "deleted": bool(r.deleted_state),
                "model_type": r.model_type, "where": None}
    rec_ids = [r.uid for r in page if r.src == "record"]
    if rec_ids:
        from services.phone import readings
        names = readings.phone_labels(conn, f.case_id)
        for r in conn.execute(text(
                "SELECT s.record_uid, s.extraction_id, s.model_type, s.title, s.deleted_state FROM phone_record_summaries "
                "s JOIN phone_interpretation_state st ON st.extraction_id = s.extraction_id AND st.generation = "
                "s.generation WHERE s.case_id = CAST(:c AS uuid) AND s.record_uid = ANY(CAST(:ids AS uuid[]))"),
                {"c": f.case_id, "ids": [str(x) for x in rec_ids]}):
            ext = str(r.extraction_id)
            out[str(r.record_uid)] = {
                "uid": str(r.record_uid), "record_uid": str(r.record_uid), "source": "other",
                "phone": {"extraction_id": ext, "label": names.get(ext, "A phone")},
                "time": T.time_block(None, zone["name"], offset_present=False, time_field=None, zone_decided=False),
                "app": None, "direction": None, "who": None, "what": r.title or r.model_type, "time_meaning": None,
                "thread": None, "attachments": 0, "deleted": bool(r.deleted_state), "model_type": r.model_type,
                "where": None}
    return out


def _where(conn, case_id, items):
    """The first position each record holds (its place), with its accuracy; a record with no position has none."""
    uids = sorted({it["record_uid"] for it in items})
    if not uids:
        return
    pts = {}
    for r in conn.execute(text(
            "SELECT DISTINCT ON (record_uid) record_uid, lat, lon, accuracy_m, precision_text FROM pv_location_point "
            "WHERE case_id = :c AND record_uid = ANY(CAST(:u AS uuid[])) AND lat IS NOT NULL AND lon IS NOT NULL "
            "ORDER BY record_uid, instant NULLS LAST, point_uid"), {"c": str(case_id), "u": uids}):
        acc = float(r.accuracy_m) if r.accuracy_m is not None else None
        pts[str(r.record_uid)] = {"lat": float(r.lat), "lon": float(r.lon), "radius_m": acc,
                                  "text": "%.5f, %.5f%s" % (float(r.lat), float(r.lon),
                                                            " (within %d m)" % round(acc) if acc else "")}
    for it in items:
        it["where"] = pts.get(it["record_uid"])


def _words(conn, case_id, items):
    """Who and what of each place, search, page and phone event in words, from the record's own report fields
    (``day_words``); messages and calls have theirs from ``_rows``."""
    others = [it for it in items if it["source"] == "other"]
    fields = DW.report_fields(conn, case_id, [it["record_uid"] for it in others])
    for it in others:
        it["who_words"], it["what_words"] = DW.other_words(it.get("model_type"), it["kind"],
                                                           fields.get(it["record_uid"], {}), it.get("what"),
                                                           it.get("where"))


def _on_timeline(conn, case_id, items):
    """Whether each record is on the case Timeline (added by a person), with the entry's key to remove it."""
    from services.timeline_entries import PREFIX, phone_source_uuid
    uids = sorted({it["record_uid"] for it in items})
    keys = {}
    if uids:
        by_source = {str(phone_source_uuid(u)): u for u in uids}
        for r in conn.execute(text(
                "SELECT id, source_id, added_by FROM timeline_entries WHERE case_id = :c AND source_kind = "
                "'phone_record' AND source_id = ANY(CAST(:s AS uuid[]))"), {"c": str(case_id), "s": list(by_source)}):
            keys[by_source[str(r.source_id)]] = {"key": PREFIX + str(r.id), "added_by": r.added_by}
    for it in items:
        on = keys.get(it["record_uid"])
        it["on_case_timeline"] = on["key"] if on else None


def locate(conn, case_id, record_uid: str) -> dict:
    """The phone and the case-zone day of a record's first time (its communication's time when it is one), for Show on
    Timeline. A record with no time gives day None."""
    row = conn.execute(text(
        "SELECT extraction_id, sort_instant AS instant FROM pv_comm_event WHERE case_id = :c AND record_uid = "
        "CAST(:r AS uuid) ORDER BY sort_instant NULLS LAST LIMIT 1"), {"c": str(case_id), "r": record_uid}).first()
    if row is None:
        row = conn.execute(text(
            "SELECT extraction_id, instant FROM pv_timeline_entry WHERE case_id = :c AND (record_uid = CAST(:r AS uuid) "
            "OR root_record_uid = CAST(:r AS uuid)) ORDER BY is_event_time DESC, instant NULLS LAST LIMIT 1"),
            {"c": str(case_id), "r": record_uid}).first()
    if row is None:
        row = conn.execute(text("SELECT extraction_id, first_instant AS instant FROM pv_record WHERE case_id = :c AND "
                                "record_uid = CAST(:r AS uuid)"), {"c": str(case_id), "r": record_uid}).first()
    if row is None:
        raise LookupError("This record is not in this case.")
    f = _filter(case_id, [str(row.extraction_id)], list(DEFAULT_KINDS))
    zone, _ = _zone(conn, f)
    d = T.day_of(row.instant, zone["name"]) if row.instant is not None else None
    return {"extraction_id": str(row.extraction_id), "day": d.isoformat() if d else None, "record_uid": record_uid}


def record_facts(conn, case_id, record_uid: str) -> dict:
    """What the case Timeline shows for a phone record a person adds: its time (a communication's own time when it is
    one, else its first event time, else the record's first time), the case time zone, the phone it is on, and a
    plain who-and-what line. The words are the record's own (a message's text, a call's length); nothing is
    reworded."""
    c, r = str(case_id), str(record_uid)
    out = {"instant": None, "zone": streams.case_zone(conn, c)["name"], "summary": None, "extraction_id": None,
           "phone_label": None, "type": None}
    ev = conn.execute(text(
        "SELECT event_uid, extraction_id, sort_instant, kind, body, call_duration_s, app, direction FROM pv_comm_event "
        "WHERE case_id = :c AND record_uid = CAST(:r AS uuid) ORDER BY sort_instant NULLS LAST LIMIT 1"),
        {"c": c, "r": r}).first()
    if ev is not None:
        parties = conn.execute(text(
            "SELECT coalesce(name_in_record, identifier_raw) AS who, role, implied_role FROM pv_comm_party WHERE "
            "event_uid = :e ORDER BY participation_uid"), {"e": ev.event_uid}).fetchall()
        from services.phone import labels as L
        senders = [p.who for p in parties if p.who and (p.role in L.SENDER_ROLES or p.implied_role in ("sender", "caller"))]
        others = [p.who for p in parties if p.who and p.who not in senders]
        who = ("%s → %s" % (", ".join(senders), ", ".join(others)) if senders and others else
               ", ".join(senders or others))
        if ev.kind in ("call", "voicemail"):
            d = ev.call_duration_s
            what = "Call" + (", %d min %d s" % divmod(int(float(d)), 60) if d else "")
        else:
            what = ev.body or "(no text)"
        out.update(instant=ev.sort_instant, extraction_id=str(ev.extraction_id),
                   type="Call" if ev.kind in ("call", "voicemail") else "Message",
                   summary=("%s: %s" % (who, what)) if who else what)
    else:
        row = conn.execute(text(
            "SELECT extraction_id, instant, model_type, summary FROM pv_timeline_entry WHERE case_id = :c AND "
            "record_uid = CAST(:r AS uuid) AND is_event_time ORDER BY instant NULLS LAST LIMIT 1"),
            {"c": c, "r": r}).first()
        if row is None:
            row = conn.execute(text(
                "SELECT extraction_id, first_instant AS instant, model_type, title AS summary FROM pv_record WHERE "
                "case_id = :c AND record_uid = CAST(:r AS uuid)"), {"c": c, "r": r}).first()
        if row is not None:
            out.update(instant=row.instant, extraction_id=str(row.extraction_id), type=row.model_type,
                       summary=row.summary)
    if out["extraction_id"]:
        from services.phone import readings
        out["phone_label"] = readings.phone_labels(conn, c).get(out["extraction_id"], "A phone")
    if out["instant"] is not None:
        out["instant"] = out["instant"].isoformat()
    return out
