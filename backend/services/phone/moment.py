"""Around a moment, on every phone in scope (phones redesign screen 4).

One window, one lane per phone: messages and calls, places, and use of the phone (the incident window's lanes,
``pattern_of_life.day.window``). Time a phone was not recording is drawn apart from quiet time: an hour is "not
recording" by the Timeline's own rule (``timeline_lens._no_data_hours``: after the extraction, powered off, or no data
and no record held). Every pair of phones in scope gets a together-and-apart strip from the Together pair rule
(``pattern_of_life.colocation.compute``, read-only, nothing stored), so the strip and the Together screen cannot
disagree. The records list holds each message or call once with every phone that holds it (Compare phones' pairing
rule, as on screen 3), every place point and every stretch of not recording; every item is returned.

Decisions (reverse by editing the named constant): ``MAX_WINDOW`` = 7 days (a lane drawn wider than a week cannot
show single records); ``STRIP_SLOTS`` = 12 slots per strip, as the design.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from sqlalchemy import text

from services.phone import person_across as PA
from services.phone import readings
from services.phone import time_display as T

MAX_WINDOW = timedelta(days=7)
STRIP_SLOTS = 12
DELETED = ("Deleted", "Trash")
TOGETHER_WORDS = ("Two phones are together when their places, with each place's accuracy, overlap within 5 minutes "
                  "(within 150 m counts as together; coarser places only as possibly together), and apart when they "
                  "are further apart than anyone could cover at 144 km/h in the time between.")
STRIP_WORDS = {"together": "Together (within 150 m)", "maybe": "Possibly together (the places are too coarse to say)",
               "apart": "Apart", "unknown": "Not known: no places to compare"}


def parse_instant(value: str, name: str) -> datetime:
    try:
        out = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        raise ValueError("'%s' is not a date and time." % name)
    return out if out.tzinfo else out.replace(tzinfo=timezone.utc)


def hm(t, a, b, zone="UTC") -> str:
    """A time in the window's words, in ``zone``: "1:05 PM", "Mar 26, 1:00 AM" on another day (03 D-6, en-US),
    "the end of the window" at its end."""
    if t >= b:
        return "the end of the window"
    lt, la = T.local(t, zone), T.local(a, zone)
    return T.format_row(t, zone) if lt.date() == la.date() else "%s %d, %s" % (T.MONTHS[lt.month - 1][:3], lt.day,
                                                                              T.format_row(t, zone))


def _hour(t):
    return t.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def not_recording(conn, ext, a, b) -> list[dict]:
    """Stretches of ``[a, b)`` in which phone ``ext`` was not recording, merged from whole hours and clipped to the
    window."""
    from services.phone import timeline_lens
    hours = sorted(timeline_lens._no_data_hours(conn, ext, _hour(a), _hour(b) + timedelta(hours=1)))
    out = []
    for h in hours:
        s, e = max(h, a), min(h + timedelta(hours=1), b)
        if s >= e:
            continue
        if out and out[-1]["end"] >= s:
            out[-1]["end"] = max(out[-1]["end"], e)
        else:
            out.append({"start": s, "end": e})
    return out


def strip(episodes, a, b, slots=STRIP_SLOTS) -> list[dict]:
    """The window cut into ``slots`` equal slots, each ``together`` (a tight together episode overlaps it),
    ``maybe`` (only a broad one), ``apart`` (an apart episode and no together one) or ``unknown``."""
    step = (b - a) / slots
    out = []
    for i in range(slots):
        s, e = a + step * i, a + step * (i + 1)
        over = [x for x in episodes if x["start"] <= e and x["end"] >= s]
        if any(x["kind"] == "together" and x.get("breadth") == "tight" for x in over):
            st = "together"
        elif any(x["kind"] == "together" for x in over):
            st = "maybe"
        elif any(x["kind"] == "apart" for x in over):
            st = "apart"
        else:
            st = "unknown"
        out.append({"start": s.isoformat(), "end": e.isoformat(), "state": st})
    return out


def _pair_words(la, lb, episodes, zone="UTC"):
    tog = [x for x in episodes if x["kind"] == "together"]
    apart = [x for x in episodes if x["kind"] == "apart"]
    if not tog and not apart:
        return "%s and %s: no places close enough in time to compare." % (la, lb)
    parts = []
    if tog:
        parts.append("together %s" % ", ".join("%s to %s%s" % (T.format_row(x["start"], zone), T.format_row(x["end"], zone),
                                                              "" if x.get("breadth") == "tight" else " (broad)")
                                                for x in tog))
    if apart:
        parts.append("apart %s" % ", ".join("%s to %s" % (T.format_row(x["start"], zone), T.format_row(x["end"], zone))
                                             for x in apart))
    return "%s and %s: %s." % (la, lb, "; ".join(parts))


READING_STATES = ("uploaded", "capturing", "captured", "interpreting", "building_views", "queued")


def spans(conn, case_id) -> list[dict]:
    """Each active phone of the case in capture order: its tag, its first and last dated message, call or other
    record (``first``/``last``, None when it holds none) and its reading state."""
    case_id = str(case_id)
    order = PA.active_phones(conn, case_id)
    tags = readings.phone_tags(conn, case_id)
    rows = {str(r.e): r for r in conn.execute(text(
        "WITH x AS (SELECT extraction_id, min(sort_instant) AS a, max(sort_instant) AS b FROM pv_comm_event WHERE "
        "case_id = :c AND sort_instant IS NOT NULL GROUP BY 1 UNION ALL SELECT extraction_id, min(instant), "
        "max(instant) FROM pv_timeline_entry WHERE case_id = :c AND is_event_time AND instant IS NOT NULL AND "
        "instant > TIMESTAMPTZ '1971-01-01 00:00Z' AND instant < TIMESTAMPTZ '9999-01-01 00:00Z' GROUP BY 1) "
        "SELECT extraction_id AS e, min(a) AS a, max(b) AS b FROM x GROUP BY 1"), {"c": case_id})}
    states = {str(e): st for e, st in conn.execute(text(
        "SELECT extraction_id, state FROM pv_extraction WHERE case_id = :c"), {"c": case_id})}
    out = []
    for e in order:
        r = rows.get(e)
        out.append({"extraction_id": e, "tag": (tags.get(e) or {}).get("tag") or "A phone",
                    "first": r.a if r else None, "last": r.b if r else None, "state": states.get(e)})
    return out


def _covers(sp, a, b) -> bool:
    return sp["first"] is not None and sp["first"] <= b and sp["last"] >= a


def _and(words) -> str:
    words = list(words)
    return words[0] if len(words) == 1 else "%s and %s" % (", ".join(words[:-1]), words[-1])


def coverage(sps, a, b, zone) -> dict:
    """Which phones cover ``[a, b]`` and, for the others, why not, in words: "4 of the 7 phones cover this time;
    PH4 and PH5 start later, and PH7 is still being read." A partly read phone covers what it holds; it is named
    as partly read."""
    items, why = [], {"later": [], "earlier": [], "reading": [], "none": []}
    for sp in sps:
        covers = _covers(sp, a, b)
        if sp["state"] in READING_STATES:
            reason = "reading"
        elif covers:
            reason = None
        elif sp["first"] is None:
            reason = "none"
        elif sp["first"] > b:
            reason = "later"
        else:
            reason = "earlier"
        words = {None: "Covers this time.", "reading": "Still being read.", "none": "Holds no dated records.",
                 "later": "Starts later: its first record is from %s." % (
                     T.format_day_header(T.day_of(sp["first"], zone)) if sp["first"] else ""),
                 "earlier": "Ends earlier: its last record is from %s." % (
                     T.format_day_header(T.day_of(sp["last"], zone)) if sp["last"] else "")}[reason]
        if reason is None and sp["state"] == "partial":
            words = "Covers this time, but it is only partly read, so it may hold more than is shown."
        if reason:
            why[reason].append(sp["tag"])
        items.append({"extraction_id": sp["extraction_id"], "tag": sp["tag"], "covers": covers and reason is None,
                      "reason": reason, "words": words,
                      "first": T.iso(sp["first"]), "last": T.iso(sp["last"])})
    n = sum(1 for x in items if x["covers"])
    parts = []
    for k, verb in (("later", ("starts later", "start later")), ("earlier", ("ends earlier", "end earlier")),
                    ("reading", ("is still being read", "are still being read")),
                    ("none", ("holds no dated records", "hold no dated records"))):
        if why[k]:
            parts.append("%s %s" % (_and(why[k]), verb[0] if len(why[k]) == 1 else verb[1]))
    line = "%d of the %d %s %s this time" % (n, len(items), "phone" if len(items) == 1 else "phones",
                                              "covers" if len(items) == 1 else "cover")
    if parts:
        line += "; " + (_and(parts) if len(parts) > 1 else parts[0])
    return {"phones": items, "covering": n, "line": line + "."}


def suggest(conn, case_id, sps) -> str | None:
    """A moment to open on when none is given: inside the time the most phones cover (the latest such stretch), at
    its latest message or call, so the page opens on records, never past every phone's end."""
    pts = sorted([(sp["first"], 1) for sp in sps if sp["first"]] + [(sp["last"], -1) for sp in sps if sp["last"]],
                 key=lambda x: (x[0], -x[1]))
    best, cur, lo, hi = 0, 0, None, None
    for i, (t, d) in enumerate(pts):
        cur += d
        if d == 1 and cur >= best and i + 1 < len(pts):
            best, lo, hi = cur, t, pts[i + 1][0]
    if lo is None:
        return None
    ids = [sp["extraction_id"] for sp in sps if sp["first"] and sp["first"] <= hi and sp["last"] >= lo]
    at = conn.execute(text(
        "SELECT max(sort_instant) FROM pv_comm_event WHERE case_id = :c AND extraction_id = ANY(CAST(:e AS uuid[])) "
        "AND sort_instant >= :a AND sort_instant <= :b"), {"c": str(case_id), "e": ids, "a": lo, "b": hi}).scalar()
    return T.iso(at or (lo + (hi - lo) / 2))


def picker(conn, case_id) -> dict:
    """What the picker needs when the page is opened on its own: each phone's span and a moment to start on."""
    from services.phone import streams
    zone = streams.case_zone(conn, str(case_id))["name"]
    sps = spans(conn, case_id)
    return {"case_id": str(case_id), "zone": zone, "suggest": suggest(conn, case_id, sps),
            "phones": [{"extraction_id": sp["extraction_id"], "tag": sp["tag"], "first": T.iso(sp["first"]),
                        "last": T.iso(sp["last"]), "reading": sp["state"] in READING_STATES,
                        "partly": sp["state"] == "partial"} for sp in sps]}


def where_each(conn, scope, tag, at, a, b, zone) -> list[dict]:
    """Where each phone in scope was at ``at``, from its own place records in the window: the place that covers
    the moment ("since 8:40 AM"), else the last one before it and the next one after it, else "No place recorded"."""
    out = []
    for e in scope:
        obs = conn.execute(text(
            "SELECT o.record_uid, o.lat, o.lon, o.radius_m, o.start_utc, o.end_utc, o.source_app, s.summary FROM "
            "pol_place_observation o LEFT JOIN LATERAL (SELECT t.summary FROM pv_timeline_entry t WHERE "
            "t.record_uid = o.record_uid AND t.summary IS NOT NULL LIMIT 1) s ON true WHERE o.extraction_id = "
            "CAST(:e AS uuid) AND o.start_utc < :b AND o.end_utc >= :a ORDER BY o.start_utc, o.id"),
            {"e": e, "a": a, "b": b}).fetchall()

        def place(o):
            if o.lat is None or o.lon is None:
                return o.summary or "a place with no coordinates"
            acc = " (to within %d m)" % round(o.radius_m) if o.radius_m is not None else ""
            return "%s%s" % (o.summary or "%.5f, %.5f" % (o.lat, o.lon), acc)
        covering = [o for o in obs if o.start_utc <= at <= o.end_utc]
        before = [o for o in obs if o.end_utc < at]
        after = [o for o in obs if o.start_utc > at]
        if covering:
            o = covering[-1]
            words = "%s, since %s." % (place(o), hm(o.start_utc, a, b, zone)) if o.start_utc < at else                 "%s, at %s." % (place(o), hm(o.start_utc, a, b, zone))
            rec, ll = o.record_uid, o
        elif before or after:
            parts = []
            if before:
                parts.append("Last recorded at %s, at %s." % (place(before[-1]), hm(before[-1].end_utc, a, b, zone)))
            if after:
                parts.append("%s %s at %s." % ("Next place:" if before else "No place recorded before then. Next place:",
                                               place(after[0]), hm(after[0].start_utc, a, b, zone)))
            words = " ".join(parts)
            ll = before[-1] if before else after[0]
            rec = ll.record_uid
        else:
            words = "No place recorded between %s and %s." % (hm(a, a, b, zone), hm(b - timedelta(seconds=1), a, b, zone))
            rec, ll = None, None
        out.append({"extraction_id": e, "tag": tag(e), "words": words, "record_uid": str(rec) if rec else None,
                    "lat": ll.lat if ll is not None else None, "lon": ll.lon if ll is not None else None})
    return out


def moment(conn, case_id, start: str, end: str, phones=None, at: str | None = None,
           from_record: str | None = None) -> dict:
    """``phones`` empty: the phones that cover the window. ``at``: the moment itself (the middle of the window when
    not given). ``from_record``: the record the page was opened from, named in ``opened_from``."""
    from services.pattern_of_life import colocation, day
    from services.phone import streams
    case_id = str(case_id)
    a, b = parse_instant(start, "from"), parse_instant(end, "to")
    if b <= a:
        raise ValueError("The end of the window must be after its start.")
    if b - a > MAX_WINDOW:
        raise ValueError("Choose a window of 7 days or less.")
    mid = parse_instant(at, "at") if at else a + (b - a) / 2
    zone = streams.case_zone(conn, case_id)["name"]
    sps = spans(conn, case_id)
    cov = coverage(sps, a, b, zone)
    if phones:
        scope = PA.active_phones(conn, case_id, phones)
    else:
        scope = [x["extraction_id"] for x in cov["phones"] if x["covers"]]
    labels = readings.phone_labels(conn, case_id)
    tags = {sp["extraction_id"]: sp["tag"] for sp in sps}
    lab = (lambda e: labels.get(e, "A phone"))
    if not scope:
        return {"case_id": case_id, "from": a.isoformat(), "to": b.isoformat(), "at": mid.isoformat(), "zone": zone,
                "coverage": cov, "outside": True, "suggest": suggest(conn, case_id, sps), "phones": [], "pairs": [],
                "records": [], "places": [], "where": [], "opened_from": None,
                "summary": "No phone in this case holds records in this window.", "strip_words": STRIP_WORDS,
                "together_rule": TOGETHER_WORDS, "next_steps": []}
    w = day.window(conn, scope, labels, a, b, include_passive=False, case_id=case_id)
    lanes = w["lanes"]
    from services.phone import labels as L
    ctx = L.LabelContext(conn, case_id, "phone")

    gaps = {e: not_recording(conn, e, a, b) for e in scope}
    phones_out = []
    for e in scope:
        comm = [x for x in lanes["communications"] if x["extraction_id"] == e]
        pl = [x for x in lanes["places"] if x["extraction_id"] == e]
        use = [x for x in lanes["interaction"] if x["extraction_id"] == e]
        phones_out.append({
            "extraction_id": e, "label": lab(e), "tag": tags.get(e, lab(e)), "owner": PA._owner_name(ctx, e),
            "not_recording": [{"start": g["start"].isoformat(), "end": g["end"].isoformat()} for g in gaps[e]],
            "marks": sorted([{"kind": x["kind"] if x["kind"] in ("message", "call") else "message",
                              "at": x["at"].isoformat(), "record_uid": x["record_uid"]} for x in comm] +
                            [{"kind": "place", "at": x["at"].isoformat(), "record_uid": x["record_uid"]} for x in pl] +
                            [{"kind": "use", "at": x["at"].isoformat(), "record_uid": x["record_uid"]} for x in use],
                            key=lambda m: m["at"]),
            "counts": {"messages": sum(1 for x in comm if x["kind"] == "message"),
                       "calls": sum(1 for x in comm if x["kind"] == "call"), "places": len(pl), "use": len(use)}})

    pairs = []
    for (x, y), (_, counts, eps) in colocation.compute_pairs(conn, case_id, scope, a, b).items():
        pairs.append({"phones": [x, y], "strip": strip(eps, a, b),
                      "episodes": [{"kind": ep["kind"], "start": ep["start"].isoformat(), "end": ep["end"].isoformat(),
                                    "breadth": ep.get("breadth"), "items": ep["items"]} for ep in eps],
                      "compared": int(counts.get("pairs", 0)), "words": _pair_words(tags.get(x, lab(x)),
                                                                                   tags.get(y, lab(y)), eps, zone)})

    records = _records(conn, case_id, lanes, gaps, scope, lab, ctx, a, b, zone)
    places = [{"extraction_id": x["extraction_id"], "at": x["at"].isoformat(), "lat": x["lat"], "lon": x["lon"],
               "radius_m": x["radius_m"], "record_uid": x["record_uid"]} for x in lanes["places"]
              if x["lat"] is not None and x["lon"] is not None]
    n_rec = sum(1 for r in records if r["kind"] != "not_recording")
    holding = len({e for r in records if r["kind"] != "not_recording" for e in r["on"]})
    gap_words = ["%s has none from %s to %s because it was not recording." % (
        tags.get(e, lab(e)), hm(g["start"], a, b, zone), hm(g["end"], a, b, zone)) for e in scope for g in gaps[e]]
    summary = "%d %s in this window on %d %s." % (n_rec, "record" if n_rec == 1 else "records", holding,
                                                  "phone" if holding == 1 else "phones")
    opened = None
    if from_record:
        hit = next((r for r in records if from_record in r["record_uids"]), None)
        if hit is not None and hit["kind"] in ("message", "call"):
            words = "%s%s on %s" % ("the call" if hit["kind"] == "call" else "the message \u201c%s\u201d" % (
                hit["text"] if len(hit["text"]) <= 80 else hit["text"][:77] + "..."),
                " (%s)" % hit["who"] if hit["who"] else "", " and ".join(tags.get(e, lab(e)) for e in hit["on"]))
            opened = {"record_uid": from_record, "words": "Opened from %s." % words}
        elif hit is not None:
            opened = {"record_uid": from_record, "words": "Opened from a place recorded on %s." % " and ".join(
                tags.get(e, lab(e)) for e in hit["on"])}
    out = {"case_id": case_id, "from": a.isoformat(), "to": b.isoformat(), "at": mid.isoformat(), "zone": zone,
           "coverage": cov, "outside": False, "opened_from": opened,
           "where": where_each(conn, scope, lambda e: tags.get(e, lab(e)), mid, a, b, zone),
           "phones": phones_out,
           "pairs": pairs, "records": records, "places": places,
           "summary": " ".join([summary] + gap_words[:3] + (["%d more stretches of not recording are listed below."
                                                             % (len(gap_words) - 3)] if len(gap_words) > 3 else [])),
           "strip_words": STRIP_WORDS, "together_rule": TOGETHER_WORDS}
    out["next_steps"] = next_steps(out, lambda e: tags.get(e, lab(e)), a, b, zone)
    return out


def _records(conn, case_id, lanes, gaps, scope, lab, ctx, a, b, zone="UTC") -> list[dict]:
    comm = lanes["communications"]
    body = {str(r.event_uid): r for r in conn.execute(text(
        "SELECT event_uid, body, call_duration_s, app, kind, direction FROM pv_comm_event WHERE event_uid = "
        "ANY(CAST(:u AS uuid[]))"), {"u": [x["id"] for x in comm]})} if comm else {}
    rows = [SimpleNamespace(extraction_id=x["extraction_id"], kind=x["kind"], app=x["source_app"],
                            sort_instant=x["at"], body=getattr(body.get(x["id"]), "body", None),
                            call_duration_s=getattr(body.get(x["id"]), "call_duration_s", None),
                            direction=x["direction"], event_uid=x["id"]) for x in comm]
    out = []
    for g in PA.contacts(rows, scope):
        first = comm[g[0]]
        on = sorted({comm[i]["extraction_id"] for i in g}, key=scope.index)
        names = [p.get("name") or p.get("identifier") for p in first["parties"] if p.get("name") or p.get("identifier")]
        owner = PA._owner_name(ctx, first["extraction_id"]) or lab(first["extraction_id"])
        who = ("%s → %s" % (owner, ", ".join(names) or "unknown") if first["direction"] == "outgoing" else
               "%s → %s" % (", ".join(names) or "unknown", owner) if first["direction"] == "incoming" else
               ", ".join([owner] + names))
        r = rows[g[0]]
        if first["kind"] == "call":
            d = r.call_duration_s
            txt = "Call%s" % (", %d min" % round(float(d) / 60) if d and float(d) >= 60 else
                              ", %d s" % float(d) if d else "")
        else:
            txt = r.body or "(no text)"
        deleted = sorted({comm[i]["extraction_id"] for i in g if comm[i]["deleted_state"] in DELETED}, key=scope.index)
        out.append({"kind": first["kind"], "at": first["at"].isoformat(), "on": on, "app": first["source_app"],
                    "who": who, "text": txt, "deleted_on": deleted,
                    "record_uids": [comm[i]["record_uid"] for i in g]})
    for x in lanes["places"]:
        acc = ", accuracy %d m" % round(x["radius_m"]) if x["radius_m"] is not None else ""
        out.append({"kind": "place", "at": x["at"].isoformat(), "on": [x["extraction_id"]], "app": x["source_app"],
                    "who": None, "text": "%.5f, %.5f%s" % (x["lat"], x["lon"], acc) if x["lat"] is not None else
                    "A place with no coordinates", "deleted_on": [], "record_uids": [x["record_uid"]] if
                    x["record_uid"] else []})
    for e in scope:
        for gp in gaps[e]:
            out.append({"kind": "not_recording", "at": gp["start"].isoformat(), "end": gp["end"].isoformat(),
                        "on": [e], "app": None, "who": None,
                        "text": "No records until %s: the phone was not recording" % hm(gp["end"], a, b, zone),
                        "deleted_on": [], "record_uids": []})
    out.sort(key=lambda r: (r["at"], r["kind"] == "not_recording"))
    return out


def next_steps(out, lab, a, b, zone="UTC") -> list[dict]:
    steps = []
    gaps = [(p, g) for p in out["phones"] for g in p["not_recording"]]
    if gaps:
        p, g = max(gaps, key=lambda pg: datetime.fromisoformat(pg[1]["end"]) - datetime.fromisoformat(pg[1]["start"]))
        who = p["owner"] or p["label"]
        g0, g1 = datetime.fromisoformat(g["start"]), datetime.fromisoformat(g["end"])
        steps.append({"code": "search_gap", "title": "Find where %s was from %s to %s" % (
            who, hm(g0, a, b, zone), hm(g1, a, b, zone)),
            "why": "%s was not recording then. The other phones and the payments in that time may place them."
            % p["label"], "action": "Search that time", "from": g["start"], "to": g["end"]})
    dels = [r for r in out["records"] if r["deleted_on"]]
    if dels:
        r = dels[0]
        steps.append({"code": "open_deleted", "title": "Read the deleted %s message in its chat" % T.format_row(datetime.fromisoformat(r["at"]), zone),
                      "why": "Deleted on %s%s." % (" and ".join(map(lab, r["deleted_on"])),
                                                   ", and kept on %s" % " and ".join(
                                                       lab(e) for e in r["on"] if e not in r["deleted_on"])
                                                   if len(r["on"]) > len(r["deleted_on"]) else ""),
                      "action": "Open the thread", "record_uid": r["record_uids"][0]})
    tog = [p for p in out["pairs"] if any(e["kind"] == "together" for e in p["episodes"])]
    if tog:
        p = tog[0]
        steps.append({"code": "corroborate", "title": "Test whether %s and %s are together at other key times"
                      % tuple(lab(e) for e in p["phones"]), "why": p["words"], "action": "Corroborate",
                      "phones": p["phones"]})
    shared = [r for r in out["records"] if len(r["on"]) > 1]
    if shared:
        steps.append({"code": "compare", "title": "Compare what the phones hold for this window",
                      "why": "%d %s here %s on more than one phone." % (
                          len(shared), "record" if len(shared) == 1 else "records",
                          "is" if len(shared) == 1 else "are"), "action": "Open the list"})
    if b - a < timedelta(hours=24):
        la = T.local(a, zone)
        d0 = la.replace(hour=0, minute=0, second=0, microsecond=0)
        steps.append({"code": "wider", "title": "Widen to the whole of %s" % d0.strftime("%B %-d, %Y"),
                      "why": "See what led up to this window and what followed on all %d phones." % len(out["phones"]),
                      "action": "Show the whole day", "from": T.day_bounds(d0.date(), zone)[0].isoformat(),
                      "to": T.day_bounds(d0.date(), zone)[1].isoformat()})
    for i, s in enumerate(steps):
        s["rank"] = i + 1
    return steps
