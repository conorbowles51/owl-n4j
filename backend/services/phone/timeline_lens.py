"""The Case Timeline phone lens (03 section 9): phone activity merged into the Timeline day by day, read from the
phone views through windows, never written as timeline nodes.

A lens entry is either a communication (one row per event, the same rows, copies and filter as Conversations, so
a total under a filter equals the Conversations total for the same filter and kinds, T-1) or another record's
event time from ``pv_timeline_entry`` (a location, a web visit, a device event...), one row per time value. A
communication's own records never appear twice: entries of a record that is, or belongs to, a communication are
left to the communication row.

Kinds of entry (``lens_kinds``): ``messages``, ``calls``, ``emails`` (communications), ``media``, ``locations``,
``navigation``, ``web``, ``app_use``, ``apps``, ``accounts``, ``device``, ``sensor``, ``other``. The default is messages, calls, emails, media,
locations and navigation; device events and sensor samples are off and their number is stated (T-7).

Lanes (``lane_by``): one per phone (default), per person (from the participant filter), per activity class or per
kind. ``buckets`` gives the counts per lane per hour or day for the Lanes view, with the periods where a phone has
no data marked ``no_data`` (from 04's hour states), distinct from a period with no matching entries (T-6).
"""
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone
from typing import List, Literal, NamedTuple, Optional

from pydantic import Field
from sqlalchemy import text

from services.phone import streams
from services.phone import time_display as T
from services.phone.filters import StreamFilter, snapshot

LensKind = Literal["messages", "calls", "emails", "media", "locations", "navigation", "web", "app_use", "apps",
                   "accounts", "device", "sensor", "other"]
COMM_GROUPS = {"messages": ["message", "chat_activity"], "calls": ["call", "voicemail"], "emails": ["email"]}
# navigation was part of locations until cf-phoneapps; it stays on by default so the default shows the same records
DEFAULT_KINDS = ["messages", "calls", "emails", "media", "locations", "navigation"]
HIDDEN_BY_DEFAULT = ("device", "sensor")
KIND_WORDS = {"messages": "Messages", "calls": "Calls", "emails": "Emails", "media": "Photos and media",
              "locations": "Locations", "navigation": "Navigation", "web": "Web and searches",
              "app_use": "App use", "apps": "Installed apps and notifications", "accounts": "Accounts",
              "device": "Device activity", "sensor": "Sensor readings", "other": "Other records"}
# record types of the non-communication entries, by kind; anything not listed is "other"
MODEL_KINDS = {
    "locations": ("Location", "WirelessNetwork", "CellTower", "LocationStay"),
    "media": ("Attachment", "FileDownload", "Photo", "Video", "Audio", "Recording", "VoiceMemo"),
    "web": ("VisitedPage", "SearchedItem", "WebBookmark", "Cookie"),
    "app_use": ("ApplicationUsage", "AppsUsageLog"),
    "apps": ("InstalledApplication", "Notification"),
    "accounts": ("UserAccount", "Password", "Autofill", "User", "Contact"),
    "device": ("DeviceEvent", "PoweringEvent", "NetworkUsage", "DeviceConnectivity", "BluetoothDevice",
               "Log", "MobileCard"),
    "sensor": ("ActivitySensorData", "SensorReading", "HealthData"),
}
ACTIVITY_CLASSES = ("interaction", "device_state", "passive", "unknown")
CLASS_WORDS = {"interaction": "Someone using the phone", "device_state": "Device state", "passive": "Passive records",
               "unknown": "Class not known"}
WINDOW_MAX = 1000
APP_NOT_NAMED = "App not named in the report"
DAY_BUCKET_MAX_DAYS = 3700    # the screen asks for weeks beyond this (an "All" span over ten years)
WEEK_BUCKET_MAX_DAYS = 36600
CASE_EVENTS_LANE = {"key": "case_events", "label": "Case events"}


class _Count(NamedTuple):
    day: Optional[date]
    lane: Optional[str]
    src: Optional[str]
    n: int


class TimelineLensFilter(StreamFilter):
    lens_kinds: List[LensKind] = Field(default_factory=lambda: list(DEFAULT_KINDS))
    model_types: List[str] = Field(default_factory=list)
    activity_classes: List[Literal["interaction", "device_state", "passive", "unknown"]] = Field(default_factory=list)
    # "app": the communication's app as the report names it (null when it names none); the Phones page's Apps counts.
    lane_by: Literal["phone", "person", "activity_class", "kind", "app"] = "phone"
    # "many": a communication whose copy is on another phone in scope (same kind, same minute, same text; a call also
    # the same length); "one": a communication on no other phone in scope. Only communications are judged, so the
    # other entries are left out while it is set (the screen says so).
    copies_on: Optional[Literal["one", "many"]] = None
    # "once": a message or call held on several phones in scope is one row (pd-multi, Several phones together), the
    # copy on the phone earliest in the case's capture order; the row names every phone holding it (``held_on``).
    # The copy rule is copies_on's: same kind, same minute and same text (a call, the same length).
    copies_across: Optional[Literal["once"]] = None
    # The index's ``hidden`` count of device events and sensor readings (T-7) is for the Timeline lens's note. A screen
    # that counts every kind itself (the Phones page's What) sends false: the count reads every time value of the
    # case's phones, 6-8 s on the largest case (cf-phonetime, 13 Dec 2026).
    count_hidden: bool = True


# The rule behind copies_on, on the communication row ``ev``; the phones in scope are :cp_phones (null = every phone).
COPY_ON_OTHER_PHONE_SQL = (
    "EXISTS (SELECT 1 FROM pv_comm_event o WHERE o.case_id = ev.case_id AND o.extraction_id <> ev.extraction_id "
    "AND (CAST(:cp_phones AS uuid[]) IS NULL OR o.extraction_id = ANY(CAST(:cp_phones AS uuid[]))) "
    "AND o.kind = ev.kind AND ev.sort_instant IS NOT NULL "
    "AND date_trunc('minute', o.sort_instant) = date_trunc('minute', ev.sort_instant) "
    "AND (CASE WHEN ev.kind IN ('call', 'voicemail') THEN o.call_duration_s IS NOT DISTINCT FROM ev.call_duration_s "
    "ELSE coalesce(ev.body, '') <> '' AND o.body = ev.body END))")
COPIES_WORDS = {"one": "On one phone only", "many": "On more than one phone"}
# The copy key of the communication row ``m`` under copies_on's rule; null for a row that has no copy elsewhere by
# that rule (no time, or a message with no text).
COPY_KEY_SQL = (
    "m.kind, date_trunc('minute', m.sort_instant), CASE WHEN m.sort_instant IS NULL OR (m.kind NOT IN ('call', "
    "'voicemail') AND coalesce(m.body, '') = '') THEN m.event_uid::text END, CASE WHEN m.kind IN ('call', "
    "'voicemail') THEN coalesce(m.call_duration_s::text, '-') ELSE m.body END")


# Navigation (cf-phoneapps): trips and routes (``Journey``), and searches and places recorded by a maps, ride or
# navigation app: a ``SearchedItem`` or ``Location`` whose own ``Source`` field names one of ``NAV_APPS``. The record's
# field is read, not its summary line: on live (13 Dec 2026) the summary named the app on 125 of the 250 maps searches,
# the typed words on the rest. A maps app's places count here, not under Locations, so a phone's navigation is one count
# on every screen (Day by day, the all-phones timeline, the phone's Navigation list). Reversed by editing ``NAV_APPS``
# and ``NAV_MODELS``.
NAV_APPS = ("maps", "waze", "uber", "lyft", "navig", "sygic", "here we go", "tomtom", "copilot", "citymapper",
            "moovit", "find my")
NAV_MODELS = ("SearchedItem", "Location")
NAV_REGEX = "(%s)" % "|".join(NAV_APPS)


def nav_uids(conn, case_id) -> list:
    """The case's searches and places a navigation app recorded (``NAV_MODELS`` whose ``Source`` names one of
    ``NAV_APPS``), as record ids: the ``:nav_uids`` every query using ``_kind_sql`` binds. Read once per query, not per
    row: a lookup per row stops PostgreSQL from reading the timeline with parallel workers (Day by day on the largest
    phone: 85.8 s against 50.5 s, live, 13 Dec 2026); this read took 0.4 s on the largest case (1,980 records)."""
    return [str(r[0]) for r in conn.execute(text(
        "SELECT DISTINCT t.record_uid FROM phone_texts t WHERE t.case_id = CAST(:c AS uuid) AND t.extraction_id = "
        "ANY(ARRAY(SELECT e.id FROM phone_extractions e WHERE e.case_id = CAST(:c AS uuid))) AND t.model_type = "
        "ANY(CAST(:m AS text[])) AND t.field_name = 'Source' AND t.value_index = 0 AND lower(t.value) ~ :rx"),
        {"c": str(case_id), "m": list(NAV_MODELS), "rx": NAV_REGEX})]


def nav_sql(alias="t") -> str:
    """Whether the row ``alias`` is navigation; the query binds ``:nav_uids`` (``nav_uids``)."""
    return "(%s.model_type = 'Journey' OR %s.record_uid = ANY(CAST(:nav_uids AS uuid[])))" % (alias, alias)


def _kind_sql(col="t.model_type", nav=True):
    """The kind of the row ``t``. With ``nav`` the query binds ``:nav_uids``; without, navigation records read as
    locations and web (only for a question navigation cannot change: device and sensor counts)."""
    parts = ["WHEN %s = ANY(CAST(ARRAY[%s] AS text[])) THEN '%s'" % (col, ", ".join("'%s'" % m for m in models), k)
             for k, models in MODEL_KINDS.items()]
    if not nav:
        return "CASE %s ELSE 'other' END" % " ".join(parts)
    return "CASE WHEN %s THEN 'navigation' %s ELSE 'other' END" % (nav_sql(col.split(".")[0]), " ".join(parts))


def _stream_filter(f: TimelineLensFilter) -> StreamFilter | None:
    """The Conversations filter behind the communication rows, or None when no communication kind is chosen."""
    chosen = [k for g in f.lens_kinds if g in COMM_GROUPS for k in COMM_GROUPS[g]]
    if f.kinds:
        chosen = [k for k in chosen if k in f.kinds]
    if not chosen or (f.activity_classes and "interaction" not in f.activity_classes) or f.model_types:
        return None
    body = f.model_dump(exclude={"lens_kinds", "model_types", "activity_classes", "lane_by", "copies_on",
                                 "copies_across", "count_hidden"})
    body["kinds"] = chosen
    return StreamFilter.model_validate(body)


def _other_applies(f: TimelineLensFilter) -> bool:
    """Filters that only communications have (a conversation, a direction, an app, a badge, Between) leave the other
    entries out rather than pretend they matched."""
    fl = f.flags
    if f.copies_on:
        return False
    return not (f.threads or f.directions or f.apps or f.participant_mode in ("between", "sent_by", "sent_to")
                or any(v is not None for v in (fl.carved, fl.unreadable, fl.synced, fl.has_attachment)))


class _Other:
    """WHERE and parameters of the non-communication entries."""

    def __init__(self, conn, f: TimelineLensFilter, kinds):
        self.p = {"case": f.case_id, "kinds": list(kinds), "nav_uids": nav_uids(conn, f.case_id)}
        w = ["t.case_id = :case", "(%s) = ANY(CAST(:kinds AS text[]))" % _kind_sql(),
             "(t.is_event_time OR t.instant IS NULL)",
             "NOT EXISTS (SELECT 1 FROM pv_comm_event c WHERE c.record_uid = t.record_uid OR c.record_uid = "
             "t.root_record_uid)"]
        if f.phones:
            w.append("t.extraction_id = ANY(CAST(:phones AS uuid[]))")
            self.p["phones"] = f.phones
        if f.model_types:
            w.append("t.model_type = ANY(CAST(:models AS text[]))")
            self.p["models"] = f.model_types
        if f.activity_classes:
            w.append("coalesce(t.activity_class, 'unknown') = ANY(CAST(:classes AS text[]))")
            self.p["classes"] = list(f.activity_classes)
        if f.deleted_states:
            vals = [v for v in f.deleted_states if v is not None]
            parts = ["t.deleted_state = ANY(CAST(:del AS text[]))"] if vals else []
            self.p["del"] = vals
            if None in f.deleted_states:
                parts.append("t.deleted_state IS NULL")
            w.append("(%s)" % " OR ".join(parts))
        dated = []
        if f.from_instant:
            dated.append("t.instant >= :fi")
            self.p["fi"] = f.from_instant
        if f.to_instant:
            dated.append("t.instant <= :ti")
            self.p["ti"] = f.to_instant
        if dated:
            w.append("((%s)%s)" % (" AND ".join(dated), " OR t.instant IS NULL" if f.include_no_time else ""))
        elif not f.include_no_time:
            w.append("t.instant IS NOT NULL")
        if f.participants:
            keys = streams._person_keys(conn, f.case_id, f.participants) if f.expand_person_identities else \
                {k: [k] for k in f.participants}
            # the phone's owner takes part in every entry of the phone (it is the owner's phone), so a participant
            # that is, or is linked to, the owner matches every entry; only the others narrow the entries
            sets = [[k for k in keys[p] if k != streams.PHONE_OWNER] for p in f.participants
                    if streams.PHONE_OWNER not in keys[p]]
            if f.participant_mode == "all":
                for i, s in enumerate(sets):
                    w.append("t.identity_keys && CAST(:pk%d AS text[])" % i)
                    self.p["pk%d" % i] = s
            elif len(sets) == len(f.participants):
                w.append("t.identity_keys && CAST(:pk AS text[])")
                self.p["pk"] = sorted({k for s in sets for k in s})
        if f.significant_only:
            from services.phone import significant
            w.append("t.identity_keys && CAST(:sig AS text[])")
            self.p["sig"] = significant.identity_keys(conn, f.case_id)
        if f.text.query.strip():
            from services.phone import fold as F
            if f.text.exact_characters:
                w.append("EXISTS (SELECT 1 FROM pv_text x WHERE x.record_uid = t.record_uid AND NOT x.is_sensitive AND position(:tq in "
                         "lower(x.value)) > 0)")
                self.p["tq"] = F.fold(f.text.query, exact=True)
            else:
                q = F.fold(f.text.query)
                w.append("EXISTS (SELECT 1 FROM pv_text x WHERE x.record_uid = t.record_uid AND NOT x.is_sensitive AND x.value_folded LIKE "
                         ":tq)")
                self.p["tq"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        self.where = " AND ".join(w)


def _parts(conn, f: TimelineLensFilter):
    sf = _stream_filter(f)
    other_kinds = [k for k in f.lens_kinds if k not in COMM_GROUPS]
    other = _Other(conn, f, other_kinds) if other_kinds and _other_applies(f) else None
    return sf, other


def _lane_key_comm(f, q):
    if f.lane_by == "phone":
        return "ev.extraction_id::text"
    if f.lane_by == "app":
        return "ev.app"
    if f.lane_by == "activity_class":
        return "'interaction'"
    if f.lane_by == "kind":
        return ("CASE WHEN ev.kind IN ('call', 'voicemail') THEN 'calls' WHEN ev.kind = 'email' THEN 'emails' "
                "ELSE 'messages' END")
    # person: the first selected participant (in the order chosen) who takes part in the event
    keys = [k for k in f.participants if k != streams.PHONE_OWNER]
    if not keys:
        return "'everyone'"
    return ("coalesce((SELECT k FROM unnest(CAST(%s AS text[])) WITH ORDINALITY AS u(k, n) WHERE EXISTS (SELECT 1 "
            "FROM phone_participations p WHERE p.record_uid = ev.record_uid AND p.generation = ev.generation AND "
            "p.identity_key = u.k) ORDER BY n LIMIT 1), 'others')" % q._p(keys))


def _lane_key_other(f, other):
    if f.lane_by == "phone":
        return "t.extraction_id::text"
    if f.lane_by == "app":
        return "NULL::text"
    if f.lane_by == "activity_class":
        return "coalesce(t.activity_class, 'unknown')"
    if f.lane_by == "kind":
        return _kind_sql()
    keys = [k for k in f.participants if k != streams.PHONE_OWNER]
    if not keys:
        return "'everyone'"
    other.p["lk"] = keys
    return ("coalesce((SELECT k FROM unnest(CAST(:lk AS text[])) WITH ORDINALITY AS u(k, n) WHERE u.k = "
            "ANY(t.identity_keys) ORDER BY n LIMIT 1), 'others')")


def _union(conn, f, zone, extra_comm=(), extra_other=(), cols=("uid", "src", "instant", "lane"), other_lane=None):
    """SQL of the matching entries of both sources with a common shape, and its parameters. ``other_lane``: an SQL
    expression on ``t`` to use as the lane of the non-communication entries instead of the filter's own."""
    sf, other = _parts(conn, f)
    sels, params = [], {}
    if sf is not None:
        q, _ = streams._query(conn, sf)
        lane = _lane_key_comm(f, q)
        if f.copies_on:
            extra_comm = list(extra_comm) + [COPY_ON_OTHER_PHONE_SQL if f.copies_on == "many"
                                             else "NOT " + COPY_ON_OTHER_PHONE_SQL]
            params["cp_phones"] = f.phones or None
        inner = q.matched_sql(list(extra_comm))
        # the lane expression refers to ev: compute it inside the matched rows
        inner = inner.replace("SELECT ev.*,", "SELECT ev.*, %s AS lane," % lane, 1)
        xo = _scope_phones(conn, f) if f.copies_across == "once" else []
        if len(xo) > 1:
            # among the matching rows, the copies of one message on several phones keep the rows of the phone first
            # in capture order; rows on one phone are never merged here (that phone's own copy groups did that).
            # Measured 3 Dec on the largest case (14 phones, 417k messages and calls, load 25-40): the count 13-18 s
            # without, 27-30 s with; a NOT EXISTS per row instead ran over 7 minutes.
            params["xo"] = xo
            sels.append(
                "SELECT uid, src, instant, lane FROM (SELECT m.event_uid AS uid, 'comm' AS src, m.sort_instant AS "
                "instant, m.lane, m.extraction_id AS ext, first_value(m.extraction_id) OVER (PARTITION BY "
                "%s ORDER BY array_position(CAST(:xo AS uuid[]), m.extraction_id)) AS first_ext FROM (%s) m WHERE %s) z "
                "WHERE ext = first_ext"
                % (COPY_KEY_SQL, inner, streams._shown(sf).replace("copy_rank", "m.copy_rank")))
        else:
            sels.append("SELECT m.event_uid AS uid, 'comm' AS src, m.sort_instant AS instant, m.lane FROM (%s) m "
                        "WHERE %s" % (inner, streams._shown(sf)))
        params.update(q.params)
    if other is not None:
        lane = other_lane or _lane_key_other(f, other)
        w = other.where + "".join(" AND " + x for x in extra_other)
        sels.append("SELECT t.entry_uid AS uid, 'other' AS src, t.instant, %s AS lane FROM pv_timeline_entry t WHERE %s"
                    % (lane, w))
        params.update(other.p)
    if not sels:
        sels.append("SELECT NULL::uuid AS uid, NULL::text AS src, NULL::timestamptz AS instant, NULL::text AS lane "
                    "WHERE false")
    return " UNION ALL ".join(sels), params


def _lane_labels(conn, f, keys) -> dict:
    if f.lane_by == "phone":
        from services.phone import readings
        names = readings.phone_labels(conn, f.case_id)
        return {k: names.get(k, "A phone") for k in keys}
    if f.lane_by == "activity_class":
        return {k: CLASS_WORDS.get(k, k) for k in keys}
    if f.lane_by == "kind":
        return {k: KIND_WORDS.get(k, k) for k in keys}
    if f.lane_by == "app":
        return {k: k or APP_NOT_NAMED for k in keys}
    from services.phone import labels as L
    ctx = L.LabelContext(conn, f.case_id, f.names.mode)
    ctx.load([k for k in keys if k not in ("others", "everyone")])
    out = {}
    for k in keys:
        if k == "others":
            out[k] = "Others"
        elif k == "everyone":
            out[k] = "Everyone"
        else:
            lab = ctx.label(None, identity_key=k)
            out[k] = lab["name"] or (lab["identifier"] or {}).get("display") or k
    return out


def hidden_counts(conn, f: TimelineLensFilter) -> dict:
    """The device events and sensor readings of the case's phones (in scope) that the lens is not showing (T-7)."""
    shown = set(f.lens_kinds)
    if not f.count_hidden or {"device", "sensor"} <= shown:
        return {"count": 0, "by_kind": {}, "words": None}
    p = {"case": f.case_id, "phones": f.phones or None}
    rows = conn.execute(text(
        "SELECT %s AS k, count(*) FROM pv_timeline_entry t WHERE t.case_id = :case AND (t.is_event_time OR t.instant "
        "IS NULL) AND (CAST(:phones AS uuid[]) IS NULL OR t.extraction_id = ANY(CAST(:phones AS uuid[]))) AND %s IN "
        "('device', 'sensor') GROUP BY 1" % (_kind_sql(nav=False), _kind_sql(nav=False))), p).fetchall()
    counts = {k: int(n) for k, n in rows if k not in shown}
    n = sum(counts.values())
    words = None
    if n:
        words = "%s device %s and sensor readings hidden." % ("{:,}".format(n), "event" if n == 1 else "events")
    return {"count": n, "by_kind": counts, "words": words}


# The index's counts per day, lane and source, kept per process under the list's snapshot token (the filter, every
# phone's generation and standing, phone decisions, the case zone), so a second visit reads no phone row again. Phone
# reference 1 (14 phones, 411,586 messages and calls), 13 Dec 2026 at load 20-40: the count took 10-16 s each visit.
# Names are not kept: the lane labels are read again on every call, so a renamed phone shows its new name at once.
_INDEX_CACHE: dict = {}
_INDEX_CACHE_LIMIT = 64
_index_lock = threading.Lock()


def _index_counts(conn, f: TimelineLensFilter, zone: dict, zn: str) -> list:
    key = snapshot(conn, f, extra="lens-index|%s" % zn)
    with _index_lock:
        hit = _INDEX_CACHE.get(key)
    if hit is not None:
        return list(hit)
    sql, p = _union(conn, f, zone)
    p["zone"] = zn
    rows = [_Count(r.day, r.lane, r.src, int(r.n)) for r in conn.execute(text(
        "WITH u AS (%s) SELECT CASE WHEN instant IS NULL THEN NULL ELSE ((CASE WHEN instant < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN instant >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE instant AT TIME ZONE :zone END))::date END AS "
        "day, lane, src, count(*) AS n FROM u GROUP BY 1, 2, 3" % sql), p)]
    with _index_lock:
        while len(_INDEX_CACHE) >= _INDEX_CACHE_LIMIT:
            _INDEX_CACHE.pop(next(iter(_INDEX_CACHE)))
        _INDEX_CACHE[key] = tuple(rows)
    return rows


def index(conn, f: TimelineLensFilter) -> dict:
    zone = streams.resolve_zone(conn, f)
    zn = "UTC" if T.is_utc(zone["name"]) else zone["name"]
    rows = _index_counts(conn, f, zone, zn)
    days, lanes, no_time, comm = {}, {}, 0, 0
    for r in rows:
        n = int(r.n)
        lanes[r.lane] = lanes.get(r.lane, 0) + n
        comm += n if r.src == "comm" else 0
        if r.day is None:
            no_time += n
            continue
        d = days.setdefault(r.day, {"count": 0, "by_lane": {}})
        d["count"] += n
        d["by_lane"][r.lane] = d["by_lane"].get(r.lane, 0) + n
    order = sorted(days, reverse=f.sort == "newest_first")
    labels = _lane_labels(conn, f, list(lanes))
    total = sum(lanes.values())
    out = streams.envelope(conn, f, counts={"entries": total, "events": total, "communications": comm,
                                            "other": total - comm, "no_time": no_time})
    out.update({
        "snapshot": snapshot(conn, f),
        "items": [{"day": d.isoformat(), "count": days[d]["count"], "by_lane": days[d]["by_lane"],
                   "offsets": T.day_offsets(d, zone["name"]), "header": T.format_day_header(d),
                   "zone_label": T.zone_label(d, zone["name"])} for d in order],
        "no_time_position": "first" if f.sort == "newest_first" else "last", "sort": f.sort,
        "no_time_count": no_time, "total": total,
        "lanes": sorted(({"key": k, "label": labels.get(k, k), "count": n} for k, n in lanes.items()),
                        key=lambda x: (x["label"] or "", x["key"])),
        "hidden": hidden_counts(conn, f), "full_load_rows": streams.FULL_LOAD_ROWS,
        "zone": {"name": zone["name"], "label": zone["display_name"], "basis": zone["basis"], "mode": zone["mode"],
                 "note": zone["note"]},
        "kinds": [{"key": k, "label": KIND_WORDS[k], "on": k in f.lens_kinds} for k in KIND_WORDS],
        "comm_filter_applies": _stream_filter(f) is not None, "other_filter_applies": _other_applies(f)})
    return out


def window(conn, f: TimelineLensFilter, *, snapshot_token, day, offset=0, limit=200, until_day=None) -> dict:
    """Rows of one day (or the no-time group, ``day`` null) by offset. With ``until_day``, the rows of every day from
    ``day`` to ``until_day`` (either order, both included) in one list, in the order each day's own window lists
    them, so a list that loads a whole short result asks once per 1,000 rows, not once per day (followups 26 Nov:
    275 entries took 113 requests on the Corwen Street case)."""
    if snapshot(conn, f) != snapshot_token:
        raise streams.StaleSnapshot()
    limit = max(1, min(int(limit), WINDOW_MAX))
    zone = streams.resolve_zone(conn, f)
    day_d = date.fromisoformat(day) if day else None
    if day_d is None:
        ec, eo = ["ev.sort_instant IS NULL"], ["t.instant IS NULL"]
        bounds = {}
    else:
        last = date.fromisoformat(until_day) if until_day else day_d
        start, end = T.day_bounds(min(day_d, last), zone["name"])[0], T.day_bounds(max(day_d, last), zone["name"])[1]
        ec = ["ev.sort_instant >= CAST(:d0 AS timestamptz)", "ev.sort_instant < CAST(:d1 AS timestamptz)"]
        eo = ["t.instant >= CAST(:d0 AS timestamptz)", "t.instant < CAST(:d1 AS timestamptz)"]
        bounds = {"d0": start, "d1": end}
    sql, p = _union(conn, f, zone, ec, eo)
    p.update(bounds)
    d = "DESC" if f.sort == "newest_first" else "ASC"
    page = conn.execute(text("WITH u AS (%s) SELECT uid, src, lane FROM u ORDER BY instant %s, src, uid %s OFFSET %d "
                             "LIMIT %d" % (sql, d, d, max(0, int(offset)), limit)), p).fetchall()
    comm_ids = [r.uid for r in page if r.src == "comm"]
    other_ids = [r.uid for r in page if r.src == "other"]
    rows = {}
    sf = _stream_filter(f)
    if comm_ids and sf is not None:
        q, ctx = streams._query(conn, sf)
        q.params["ids"] = comm_ids
        found = conn.execute(text("WITH m AS (%s) SELECT * FROM m WHERE event_uid = ANY(CAST(:ids AS uuid[]))"
                                  % q.matched_sql()), q.params).fetchall()
        for r, built in zip(found, streams.build_rows(conn, ctx, found, zone["name"], sf)):
            rows[str(r.event_uid)] = dict(built, model_type=None, field_path=None, field_meaning=None,
                                          activity_class="interaction",
                                          lens_kind="calls" if built["kind"] in ("call", "voicemail") else
                                          "emails" if built["kind"] == "email" else "messages")
    if other_ids:
        from services.phone import phone_setup, readings
        names = readings.phone_labels(conn, f.case_id)
        found = conn.execute(text(
            "SELECT t.*, %s AS lens_kind FROM pv_timeline_entry t WHERE t.case_id = :c AND t.entry_uid = "
            "ANY(CAST(:ids AS uuid[]))" % _kind_sql()), {"c": f.case_id, "ids": other_ids,
                                                       "nav_uids": nav_uids(conn, f.case_id)}).fetchall()
        zone_decided = phone_setup.zone_decided_times(conn, f.case_id, [r.record_uid for r in found])
        for r in found:
            ext = str(r.extraction_id)
            # the StreamRow shape (03 4.5), so the one phone list shows, badges and copies it like a message
            rows[str(r.entry_uid)] = {
                "event_uid": str(r.entry_uid), "record_uid": str(r.record_uid), "kind": "record",
                "phone": {"extraction_id": ext, "label": names.get(ext, "A phone")}, "app": None, "thread": None,
                "direction": "none",
                "time": T.time_block(r.instant, zone["name"], offset_present=r.instant is not None,
                                     time_field=r.field_path, zone_decided=(str(r.record_uid), r.field_path) in zone_decided),
                "from": None, "to": [], "body": r.summary,
                "subject": "%s: %s" % (KIND_WORDS.get(r.lens_kind, "Record"), r.model_type),
                "call": None, "attachments": [], "flags": ["deleted"] if r.deleted_state else [],
                "copies": {"count": 1, "record_uids": [str(r.record_uid)], "apps": []},
                "owner_read": {"date_read": None, "date_played": None},
                "interpretation_level": r.interpretation_level or "generic", "line": "",
                "model_type": r.model_type, "field_path": r.field_path, "field_meaning": r.field_meaning,
                "activity_class": r.activity_class or "unknown", "lens_kind": r.lens_kind}
    if f.copies_across == "once":
        held_on(conn, f, [rows[str(u)] for u in comm_ids if str(u) in rows])
    labels = _lane_labels(conn, f, sorted({r.lane for r in page}))
    items = []
    for r in page:
        x = rows.get(str(r.uid))
        if x is None:
            continue
        items.append(dict(x, entry_uid=str(r.uid), event_uid=str(r.uid), source=r.src, lane_key=r.lane,
                          lane_label=labels.get(r.lane)))
    return streams.envelope(conn, f, items=items)


def _scope_phones(conn, f) -> list[str]:
    """The phones in scope in the case's capture order (every active phone when the filter names none)."""
    rows = [str(e) for (e,) in conn.execute(text(
        "SELECT id FROM phone_extractions WHERE case_id = :c AND standing = 'active' ORDER BY created_at, id"),
        {"c": f.case_id})]
    return [e for e in rows if not f.phones or e in set(map(str, f.phones))]


def held_on(conn, f: TimelineLensFilter, rows: list) -> None:
    """Adds to each communication row ``held_on``: every phone in scope holding the message or call (copies_on's
    rule), this one first, each ``{extraction_id, tag, label, deleted, record_uid}``; and ``differences``: words for
    where the phones disagree, each ``{code, words}``:

    - ``deleted``: deleted on some phones and kept on others ("Deleted on PH1, kept on PH6").
    - ``missing``: held on this phone only while it is between this phone's owner and the owner of another phone in
      scope, inside the time that phone's messages and calls cover ("On PH2 only, not on PH1"). The owner is the
      account the phone itself records as its own; a time outside the other phone's span says nothing."""
    if not rows:
        return
    from services.phone import labels as L, readings
    scope = _scope_phones(conn, f)
    order = {e: i for i, e in enumerate(scope)}
    tags = readings.phone_tags(conn, f.case_id)
    names = readings.phone_labels(conn, f.case_id)
    tag = (lambda e: (tags.get(e) or {}).get("tag") or "A phone")
    ids = [r["event_uid"] for r in rows]
    # A copy is in the same minute as its row, so the copies of a page lie between the page's first minute and one
    # minute after its last. Stating that span lets the case-and-time index find them: matched on the kind alone,
    # 200 rows of the largest case compared 24 million pairs (9.3 s, cf-phonetime 13 Dec 2026).
    instants = [datetime.fromisoformat(w.replace("Z", "+00:00")) for w in
                ((r.get("time") or {}).get("instant") for r in rows) if w]
    found = []
    if instants:
        lo = min(instants).replace(second=0, microsecond=0)
        hi = max(instants).replace(second=0, microsecond=0) + timedelta(minutes=1)
        found = conn.execute(text(
            "SELECT p.event_uid::text AS uid, o.extraction_id::text AS ext, o.record_uid::text AS rec, o.deleted_state "
            "FROM pv_comm_event p JOIN pv_comm_event o ON o.case_id = p.case_id AND o.extraction_id <> p.extraction_id "
            "AND o.extraction_id = ANY(CAST(:scope AS uuid[])) AND o.kind = p.kind "
            "AND o.sort_instant >= CAST(:lo AS timestamptz) AND o.sort_instant < CAST(:hi AS timestamptz) "
            "AND o.sort_instant >= date_trunc('minute', p.sort_instant) "
            "AND o.sort_instant < date_trunc('minute', p.sort_instant) + interval '1 minute' "
            "AND (CASE WHEN p.kind IN ('call', 'voicemail') THEN o.call_duration_s IS NOT DISTINCT FROM p.call_duration_s "
            "ELSE coalesce(p.body, '') <> '' AND o.body = p.body END) "
            "WHERE p.case_id = :c AND p.event_uid = ANY(CAST(:ids AS uuid[])) ORDER BY o.record_uid"),
            {"c": f.case_id, "scope": scope, "ids": ids, "lo": lo, "hi": hi}).fetchall()
    others = {}
    for x in found:
        others.setdefault(x.uid, {}).setdefault(x.ext, x)
    lone = [r for r in rows if not others.get(r["event_uid"])]
    owner_keys, spans = {}, {}
    if lone and len(scope) > 1:
        ctx = L.LabelContext(conn, f.case_id, "phone")
        owner_keys = {e: set(ctx.owner_keys(e)) for e in scope}
        spans = {str(e): (a, b) for e, a, b in conn.execute(text(
            "SELECT extraction_id, min(sort_instant), max(sort_instant) FROM pv_comm_event WHERE case_id = :c AND "
            "extraction_id = ANY(CAST(:scope AS uuid[])) GROUP BY 1"), {"c": f.case_id, "scope": scope})}
    for r in rows:
        ext = r["phone"]["extraction_id"]
        mine = {"extraction_id": ext, "tag": tag(ext), "label": names.get(ext, "A phone"),
                "deleted": bool({"Deleted", "In trash", "deleted"} & set(r.get("flags") or [])),
                "record_uid": r["record_uid"]}
        rest = sorted(others.get(r["event_uid"], {}).values(), key=lambda x: order.get(x.ext, len(order)))
        r["held_on"] = [mine] + [{"extraction_id": x.ext, "tag": tag(x.ext), "label": names.get(x.ext, "A phone"),
                                  "deleted": (x.deleted_state or "").lower() in ("deleted", "trash"),
                                  "record_uid": x.rec} for x in rest]
        r["differences"] = []
        gone = [h["tag"] for h in r["held_on"] if h["deleted"]]
        kept = [h["tag"] for h in r["held_on"] if not h["deleted"]]
        if gone and kept:
            r["differences"].append({"code": "deleted", "words": "Deleted on %s, kept on %s" % (
                " and ".join(gone), " and ".join(kept))})
        if len(r["held_on"]) == 1 and owner_keys:
            parties = {(p or {}).get("identity_key") for p in [r.get("from")] + list(r.get("to") or [])}
            when = r.get("time", {}).get("instant")
            when = datetime.fromisoformat(when.replace("Z", "+00:00")) if when else None
            missing = [e for e in scope if e != ext and parties & (owner_keys.get(e, set()) - owner_keys.get(ext, set())) and when
                       and e in spans and spans[e][0] <= when <= spans[e][1]]
            if missing:
                r["differences"].append({"code": "missing", "words": "On %s only, not on %s" % (
                    tag(ext), " or ".join(tag(e) for e in missing))})


def locate_record(conn, f: TimelineLensFilter, *, snapshot_token, record_uid) -> dict:
    """Where a phone record sits in the lens (``Show on Timeline``, 03 section 3.6): its entry's day and offset in
    the same order ``window`` lists, so the lens opens on that row. A record whose entry the lens's kinds leave out
    raises ``NotInCase``; the caller says so rather than opening somewhere else."""
    if snapshot(conn, f) != snapshot_token:
        raise streams.StaleSnapshot()
    zone = streams.resolve_zone(conn, f)
    zn = "UTC" if T.is_utc(zone["name"]) else zone["name"]
    targets = [r[0] for r in conn.execute(text(
        "SELECT event_uid FROM pv_comm_event WHERE case_id = :c AND record_uid = CAST(:r AS uuid) UNION ALL "
        "SELECT entry_uid FROM pv_timeline_entry WHERE case_id = :c AND record_uid = CAST(:r AS uuid)"),
        {"c": f.case_id, "r": str(record_uid)})]
    if not targets:
        raise streams.NotInCase("record has no timeline entry")
    sql, p = _union(conn, f, zone)
    p.update(targets=targets, zone=zn)
    hit = conn.execute(text("WITH u AS (%s) SELECT uid, src, instant FROM u WHERE uid = ANY(CAST(:targets AS uuid[])) "
                            "ORDER BY instant, src, uid LIMIT 1" % sql), p).first()
    if hit is None:
        raise streams.NotInCase("record not in this lens")
    p.update(ti=hit.instant, ts=hit.src, tu=hit.uid)
    tie = "(src < :ts OR (src = :ts AND uid %s CAST(:tu AS uuid)))" % (">" if f.sort == "newest_first" else "<")
    if hit.instant is None:
        day, cond = None, "instant IS NULL AND %s" % tie
    else:
        day = T.day_of(hit.instant, zone["name"])
        start, end = T.day_bounds(day, zone["name"])
        p.update(d0=start, d1=end)
        cmp = ">" if f.sort == "newest_first" else "<"
        cond = ("instant >= CAST(:d0 AS timestamptz) AND instant < CAST(:d1 AS timestamptz) AND (instant %s "
                "CAST(:ti AS timestamptz) OR (instant = CAST(:ti AS timestamptz) AND %s))" % (cmp, tie))
    n = conn.execute(text("WITH u AS (%s) SELECT count(*) FROM u WHERE %s" % (sql, cond)), p).scalar()
    return {"day": day.isoformat() if day else None, "offset": int(n), "entry_uid": str(hit.uid)}


def _no_data_hours(conn, ext, start, end) -> set:
    from services.pattern_of_life import availability
    try:
        # no hourly rollup built for this phone yet: no claim either way, never "No data" by default
        if not conn.execute(text("SELECT to_regclass('pol_hourly_rollup') IS NOT NULL")).scalar() or \
                not conn.execute(text("SELECT EXISTS (SELECT 1 FROM pol_hourly_rollup WHERE extraction_id = :e)"),
                                 {"e": ext}).scalar():
            return set()
        states = availability.hour_states(conn, ext, start, end)
        held = availability.hours_with_records(conn, ext, start, end)
    except Exception:  # noqa: BLE001 (04's tables not built for this phone: no claim either way)
        return set()
    # an hour holding a record the lens is not showing (a notification while Apps is off) is never "No data"
    return {s["hour_utc"] for s in states if s["state"] in ("after_extraction", "powered_off")
            or (s["state"] == "no_data" and s["hour_utc"] not in held)}


def buckets(conn, f: TimelineLensFilter, *, snapshot_token, start: datetime, end: datetime,
            bucket: Literal["hour", "day", "week"]) -> dict:
    """Counts per lane per hour, day or week (weeks start on Monday) in the display zone. A phone lane's bucket is ``no_data`` when the phone holds
    no data for the whole bucket (04 hour states), which the screen draws as a hatched band, never as zero."""
    if snapshot(conn, f) != snapshot_token:
        raise streams.StaleSnapshot()
    if end <= start:
        raise ValueError("The end of the span must be after its start.")
    if bucket == "hour" and end - start > timedelta(days=7):
        raise ValueError("Hourly lanes cover at most 7 days; choose days for a longer span.")
    if bucket == "day" and end - start > timedelta(days=DAY_BUCKET_MAX_DAYS):
        raise ValueError("Daily lanes cover at most ten years; choose weeks for a longer span.")
    if bucket == "week" and end - start > timedelta(days=WEEK_BUCKET_MAX_DAYS):
        raise ValueError("Weekly lanes cover at most a hundred years.")
    zone = streams.resolve_zone(conn, f)
    zn = "UTC" if T.is_utc(zone["name"]) else zone["name"]
    tz = T.tz(zone["name"])
    step = {"hour": timedelta(hours=1), "day": timedelta(days=1), "week": timedelta(days=7)}[bucket]
    first = start.astimezone(tz).replace(minute=0, second=0, microsecond=0, tzinfo=None)
    if bucket in ("day", "week"):
        first = first.replace(hour=0)
    if bucket == "week":  # date_trunc('week') starts weeks on Monday
        first = first - timedelta(days=first.weekday())
    walls = []
    w = first
    while w.replace(tzinfo=tz) < end:
        walls.append(w)
        w = w + step
    # every bucket is whole: rows are counted from the first bucket's start to the last bucket's end in the display
    # zone, so a day's mark equals the day's list
    b0 = walls[0].replace(tzinfo=tz).astimezone(timezone.utc)
    b1 = (walls[-1] + step).replace(tzinfo=tz).astimezone(timezone.utc)
    ec = ["ev.sort_instant >= CAST(:b0 AS timestamptz)", "ev.sort_instant < CAST(:b1 AS timestamptz)"]
    eo = ["t.instant >= CAST(:b0 AS timestamptz)", "t.instant < CAST(:b1 AS timestamptz)"]
    sql, p = _union(conn, f, zone, ec, eo)
    p.update({"b0": b0, "b1": b1, "zone": zn})
    rows = conn.execute(text(
        "WITH u AS (%s) SELECT lane, date_trunc('%s', (CASE WHEN instant < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN instant >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE instant AT TIME ZONE :zone END)) AS b, count(*) AS n FROM u GROUP BY "
        "1, 2" % (sql, bucket)), p).fetchall()
    counts = {}
    for r in rows:
        counts.setdefault(r.lane, {})[r.b] = int(r.n)
    lane_keys = sorted(counts)
    if f.lane_by == "phone":
        phones = f.phones or [str(e) for (e,) in conn.execute(text(
            "SELECT id FROM phone_extractions WHERE case_id = :c AND standing = 'active'"), {"c": f.case_id})]
        lane_keys = sorted(set(lane_keys) | set(phones))
    labels = _lane_labels(conn, f, lane_keys)
    out = []
    for k in lane_keys:
        gaps = _no_data_hours(conn, k, b0, b1) if f.lane_by == "phone" else set()
        bs = []
        for wall in walls:
            s = wall.replace(tzinfo=tz).astimezone(timezone.utc)
            e = (wall + step).replace(tzinfo=tz).astimezone(timezone.utc)
            n = counts.get(k, {}).get(wall, 0)
            no_data = False
            if gaps and n == 0:  # every hour of the bucket in a no-data period
                h = s.replace(minute=0, second=0, microsecond=0)
                no_data = True
                while h < e and no_data:
                    no_data = h in gaps
                    h += timedelta(hours=1)
            bs.append({"start": s.isoformat(), "wall": wall.isoformat(), "count": n, "no_data": no_data})
        out.append({"key": k, "label": labels.get(k, k), "buckets": bs})
    return {"case_id": f.case_id, "bucket": bucket, "zone": zone["name"], "lanes": out,
            "no_data_words": "No data", "empty_words": "No matching entries"}
