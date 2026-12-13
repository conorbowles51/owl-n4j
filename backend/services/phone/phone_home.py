"""The Phones page's filters (screen 1): exact counts for What, Who and State over every phone in scope.

Each group is counted with its own choice taken off, so its other values stay choosable: What is counted with every
kind of record on, Who without the people chosen, State without the state chosen. Every count is the length of the
list the value opens (the lens ``index`` total under the same filter), so a number never promises rows the list does
not hold.

- What: one count per kind of record (``timeline_lens.KIND_WORDS``), messages and calls first.
- Who: the people taking part in the messages and calls in scope, most first, without the owners of the phones in
  scope (each owner is on their phone's card). ``people_total`` is the whole number; ``people`` holds the first
  ``PEOPLE_SHOWN`` and the screen says how many more there are.
- Apps (``app_counts``): the messages and calls by the app the report names.
- State: deleted or in the trash (every kind), and for messages and calls whether a copy is on another phone in scope
  (``timeline_lens.COPY_ON_OTHER_PHONE_SQL``: same kind, same minute, same text; a call the same length).
"""
from __future__ import annotations

import copy
import threading

from sqlalchemy import text

from services.phone import streams
from services.phone import timeline_lens as TL

PEOPLE_SHOWN = 8
DELETED_STATES = ["Deleted", "Trash"]
STATE_WORDS = {"deleted": "Deleted or in trash", "one": TL.COPIES_WORDS["one"], "many": TL.COPIES_WORDS["many"]}
ALL_KINDS = list(TL.KIND_WORDS)


def _total(conn, f: TL.TimelineLensFilter) -> int:
    zone = streams.resolve_zone(conn, f)
    sql, p = TL._union(conn, f, zone)
    return int(conn.execute(text("WITH u AS (%s) SELECT count(*) FROM u" % sql), p).scalar() or 0)


def kind_counts(conn, f: TL.TimelineLensFilter) -> list:
    g = f.model_copy(update={"lens_kinds": ALL_KINDS, "lane_by": "kind"})
    zone = streams.resolve_zone(conn, g)
    sql, p = TL._union(conn, g, zone)
    counts = {r.lane: int(r.n) for r in conn.execute(text("WITH u AS (%s) SELECT lane, count(*) AS n FROM u GROUP BY 1"
                                                          % sql), p)}
    return [{"key": k, "label": TL.KIND_WORDS[k], "count": counts.get(k, 0), "on": k in f.lens_kinds}
            for k in ALL_KINDS]


# The "Media records" group counts the media records that carry a time of their own (Photo, Video, Recording...). A
# phone's pictures, videos and sound files are its files, listed on the Media page, so the group says how many of
# those there are beside its count (lx-phonecheck, 2 Dec 2026: a real case showed "Files and media 0" beside 94,960
# pictures).
FILE_CATEGORIES = (("Image", "picture", "pictures"), ("Video", "video", "videos"),
                   ("Audio", "sound file", "sound files"))


def file_counts(conn, f: TL.TimelineLensFilter) -> dict:
    """The files of the phones in scope, as the Media page lists them (``pv_file``): every file, and the pictures,
    videos and sound files among them."""
    row = conn.execute(text(
        "SELECT count(*) AS total, %s FROM pv_file f WHERE f.case_id = :c AND (CAST(:phones AS uuid[]) IS NULL OR "
        "f.extraction_id = ANY(CAST(:phones AS uuid[])))" % ", ".join(
            "count(*) FILTER (WHERE f.category = '%s') AS %s" % (c, c.lower()) for c, _, _ in FILE_CATEGORIES)),
        {"c": f.case_id, "phones": f.phones or None}).mappings().one()
    out = {"total": int(row["total"]), "by_kind": [
        {"key": c.lower(), "label": one if row[c.lower()] == 1 else many, "count": int(row[c.lower()])}
        for c, one, many in FILE_CATEGORIES]}
    shown = [x for x in out["by_kind"] if x["count"]]
    out["words"] = ("Files on the phones: %s, of them %s. Each is on the Media page." % (
        format(out["total"], ","), ", ".join("%s %s" % (format(x["count"], ","), x["label"]) for x in shown))
        if shown else "Files on the phones: %s. Each is on the Media page." % format(out["total"], ","))
    if out["total"] == 1:
        out["words"] = out["words"].replace("Each is", "It is")
    return out


def _owner_keys(conn, f) -> set:
    from services.phone import labels as L
    ctx = L.LabelContext(conn, f.case_id, f.names.mode)
    phones = set(f.phones) if f.phones else None
    return {k for e, o in ctx.owners.items() if phones is None or e in phones for k in o["keys"]}


def people_counts(conn, f: TL.TimelineLensFilter) -> dict:
    g = f.model_copy(update={"participants": [], "participant_mode": "any"})
    sf = TL._stream_filter(g)
    if sf is None:
        return {"people": [], "people_total": 0, "applies": False}
    owners = _owner_keys(conn, f)
    items = [x for x in streams.participant_list(conn, sf, labels_for=PEOPLE_SHOWN + len(owners))["items"]
             if x["label"]["identity_key"] and x["label"]["identity_key"] not in owners]
    out = []
    for x in items[:PEOPLE_SHOWN]:
        lab = x["label"]
        words = lab["name"] or (lab["identifier"] or {}).get("display") or "Someone not named"
        out.append({"key": lab["identity_key"], "label": words, "count": x["events"], "phones": x["phones"],
                    "on": lab["identity_key"] in f.participants})
    return {"people": out, "people_total": len(items), "applies": True}


def app_counts(conn, f: TL.TimelineLensFilter) -> dict:
    """Apps: the messages and calls in scope by the app the report names, each count the length of the list the app
    opens (copies on several phones counted once when the list shows them once). Only messages and calls carry an
    app, so choosing one leaves the other kinds out; the screen says so."""
    comm = [k for k in f.lens_kinds if k in TL.COMM_GROUPS]
    g = f.model_copy(update={"apps": [], "lane_by": "app", "lens_kinds": comm})
    if not comm or TL._stream_filter(g) is None:
        return {"apps": [], "applies": False}
    zone = streams.resolve_zone(conn, g)
    sql, p = TL._union(conn, g, zone)
    rows = conn.execute(text("WITH u AS (%s) SELECT lane, count(*) AS n FROM u WHERE src = 'comm' GROUP BY 1" % sql),
                        p).fetchall()
    chosen = set(f.apps)
    out = [{"key": r.lane, "label": r.lane or TL.APP_NOT_NAMED, "count": int(r.n), "on": r.lane in chosen}
           for r in rows]
    out.sort(key=lambda x: (-x["count"], x["label"].lower()))
    return {"apps": out, "applies": True}


def state_counts(conn, f: TL.TimelineLensFilter) -> list:
    base = f.model_copy(update={"copies_on": None, "deleted_states": []})
    deleted = _total(conn, base.model_copy(update={"deleted_states": list(DELETED_STATES)}))
    comm = TL._stream_filter(base) is not None
    out = [{"key": "deleted", "label": STATE_WORDS["deleted"], "count": deleted,
            "on": sorted(v for v in f.deleted_states if v) == sorted(DELETED_STATES)}]
    for k in ("one", "many"):
        out.append({"key": k, "label": STATE_WORDS[k],
                    "count": _total(conn, base.model_copy(update={"copies_on": k})) if comm else 0,
                    "on": f.copies_on == k, "applies": comm})
    return out


def phone_spans(conn, f: TL.TimelineLensFilter) -> list:
    """Each active phone's first and last day with an event time (communications and other records), in the
    screen's zone, for its card. Every phone of the case, on or off, so a phone switched off keeps its card."""
    from services.phone import time_display as T
    zone = streams.resolve_zone(conn, f)
    zn = "UTC" if T.is_utc(zone["name"]) else zone["name"]
    rows = conn.execute(text(
        "WITH x AS (SELECT extraction_id, sort_instant AS i FROM pv_comm_event WHERE case_id = :c AND sort_instant IS "
        "NOT NULL UNION ALL SELECT extraction_id, instant FROM pv_timeline_entry WHERE case_id = :c AND is_event_time "
        "AND instant IS NOT NULL) SELECT x.extraction_id::text AS e, ((CASE WHEN min(i) < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN min(i) >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE min(i) AT TIME ZONE :z END))::date AS a, "
        "((CASE WHEN max(i) < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN max(i) >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE max(i) AT TIME ZONE :z END))::date AS b FROM x JOIN phone_extractions p ON p.id = x.extraction_id AND "
        "p.standing = 'active' GROUP BY 1"), {"c": f.case_id, "z": zn}).fetchall()
    return [{"extraction_id": r.e, "first_day": r.a.isoformat(), "last_day": r.b.isoformat()} for r in rows]


PARTS = ("kinds", "people", "states", "phones", "apps")
STATES_NOTE = ("Copies on other phones are judged for messages and calls only: same kind, same minute and same text "
               "(a call, the same length).")


# Each answer kept per process, keyed by the list's own snapshot token (``filters.snapshot``: the filter, every phone's
# generation and standing, phone decisions, the case zone) and the name sources of the Who labels, so the page asks
# the database again only when a count or a name could differ. Phone reference 1, live 26 Nov: What 19 s, Who 24-54 s,
# State 16 s on every visit (about a million records read each time).
_CACHE: dict = {}
_CACHE_LIMIT = 64
_lock = threading.Lock()
_NAME_READS = ("SELECT count(*), max(updated_at) FROM case_profiles WHERE case_id = :c",
               "SELECT count(*), max(updated_at) FROM phone_identities WHERE case_id = :c",
               "SELECT count(*), max(created_at) FROM workspace_entry_links WHERE case_id = :c",
               "SELECT count(*), max(created_at) FROM dossier_links WHERE case_id = :c",
               "SELECT count(*), max(created_at) FROM adjudications WHERE case_id = :c")


def answer_key(conn, f: TL.TimelineLensFilter, part: str | None) -> str:
    from services.phone import filters
    names = "" if part in ("kinds", "states", "phones", "apps") else repr(
        [tuple(conn.execute(text(q), {"c": f.case_id}).one()) for q in _NAME_READS])
    return filters.snapshot(conn, f, extra="facets|%s|%s" % (part, names))


def facets(conn, f: TL.TimelineLensFilter, part: str | None = None) -> dict:
    """Every group, or one (``part``), so a screen can ask for each apart and show each as it arrives. An answer is
    read again only when its key (``answer_key``) has changed."""
    key = answer_key(conn, f, part)
    with _lock:
        hit = _CACHE.get(key)
    if hit is not None:
        return copy.deepcopy(hit)
    out = _facets(conn, f, part)
    with _lock:
        while len(_CACHE) >= _CACHE_LIMIT:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = copy.deepcopy(out)
    return out


def _facets(conn, f: TL.TimelineLensFilter, part: str | None = None) -> dict:
    out = {"case_id": f.case_id}
    if part in (None, "kinds"):
        out["kinds"] = kind_counts(conn, f)
        out["files"] = file_counts(conn, f)
    if part in (None, "people"):
        people = people_counts(conn, f)
        out.update(people=people["people"], people_total=people["people_total"], people_applies=people["applies"])
    if part in (None, "states"):
        out.update(states=state_counts(conn, f), states_note=STATES_NOTE)
    if part in (None, "phones"):
        out["phones"] = phone_spans(conn, f)
    if part in (None, "apps"):
        apps = app_counts(conn, f)
        out.update(apps=apps["apps"], apps_applies=apps["applies"])
    return out
