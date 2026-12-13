"""One source of facts about each phone (pd-facts, 3 Dec 2026).

Every redesigned phone screen reads its numbers from here, so two screens never give one fact two numbers. Each count
is the length of the list it opens, built with the rule that list uses:

- messages, calls and deleted messages and calls: the Conversations list (``streams``), copies of one message shown
  once, as the list shows them; each part's condition is the one the list's filter writes (``streams.choice_sql``);
- contacts, places, web, notes and other records: the record list of their type (``type_lists``, top-level records);
- pictures, video, audio and documents: the Media list (``media``).

Parts never hide a remainder: every count's parts cover every record the count holds. Where one record sits in two
parts (an SMS and its iMessage copy count once in Messages and once under each app), the overlap is given with words,
so the parts minus the overlap are the total.

Sections, each its own call (GET /api/phones/<id>/facts/<section>): ``counts`` (A), ``shape`` (B), ``people`` (C),
``completeness`` (D), ``owner`` (E). Nothing here is a model reading; every value comes from the report, the read
views or a person's decision.
"""
from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import quote, urlencode

from sqlalchemy import text

from services.phone import streams
from services.phone import time_display as T
from services.phone.filters import StreamFilter

SECTIONS = ("counts", "shape", "people", "completeness", "owner", "attachments")


class NotFound(LookupError):
    pass


def _phone(conn, case_id, ext):
    x = conn.execute(text("SELECT * FROM pv_extraction WHERE case_id = :c AND extraction_id = CAST(:e AS uuid)"),
                     {"c": str(case_id), "e": str(ext)}).first()
    if x is None:
        raise NotFound(str(ext))
    return x


def _paths(case_id, ext):
    base = "/cases/%s/phones/%s" % (case_id, ext)
    return base, base + "/records/conversations"


def _q(params) -> str:
    return "?" + urlencode([(k, v) for k, v in params if v is not None], safe=",:-") if params else ""


def _joined(values) -> str:
    """Values for one link parameter, comma-joined and not yet escaped: ``_q`` escapes the whole query once (an app
    named "Native Messages" escaped here too reached the list as "Native%20Messages" and matched nothing)."""
    return ",".join("not-recorded" if v is None else v for v in values)


# ---- A. counts ------------------------------------------------------------------------------------------------------

APP_WORDS_NONE = "No app named in the report"
# Call outcomes as the report records them, in the words a person reads. A status not listed here is shown as the
# report writes it, so no call falls outside every part.
OUTCOMES = (("answered", "Answered", ("Established",)),
            ("missed", "Missed", ("Missed",)),
            ("declined", "Declined", ("Rejected",)),
            ("not_connected", "Not connected", ("NotEstablishedUnknownReason", "Canceled", "BusyLine")),
            ("voicemail", "Went to voicemail", ("Voicemail",)),
            ("not_recorded", "Outcome not recorded", (None, "Unknown")))
DELETED = ("Deleted", "Trash")
# record types counted from their record list, by tile; the words are a person's, the type is the list it opens
PLACES = (("Location", "Places the phone recorded"), ("Journey", "Trips"))
WEB = (("VisitedPage", "Pages visited"), ("SearchedItem", "Searches typed"), ("WebBookmark", "Bookmarks"))
NOTES = (("Note", "Notes"), ("CalendarEntry", "Calendar entries"))
COMM_MODELS = ("SMS", "MMS", "InstantMessage", "Call", "Email", "Voicemail", "Chat")
MEDIA = (("Image", "Pictures"), ("Video", "Videos"), ("Audio", "Audio and voice notes"))


def _app_base(app):
    from services.phone.overview import _app_base as base
    return base(app)


def _app_words(base):
    from services.phone.overview import APP_SOURCE_WORDS
    return APP_SOURCE_WORDS.get(base or "", base) if base else APP_WORDS_NONE


class _StreamCounts:
    """Counts of one phone's Conversations list under several choices in one read: the count of copy groups with a
    row matching each choice, which is what the list shows with that choice made (``streams.shown_counts``)."""

    def __init__(self, conn, f: StreamFilter):
        self.conn, self.f = conn, f
        self.q, _ = streams._query(conn, f)
        self.params = dict(self.q.params)
        self.cols, self.keys = [], []
        self.n = ("count(DISTINCT coalesce(ev.extraction_id::text || ':' || ev.dup_group_uid, ev.event_uid::text))%s"
                  if f.collapse_copies else "count(*)%s")

    def _p(self, value):
        name = "fx%d" % len(self.params)
        self.params[name] = value
        return ":" + name

    def add(self, key, **choice):
        """``choice``: kinds, apps, call_statuses, deleted_states (lists, as the filter takes them)."""
        conds = []
        if choice.get("kinds"):
            conds.append("ev.kind = ANY(CAST(%s AS text[]))" % self._p(list(choice["kinds"])))
        for field, col in (("apps", "app"), ("call_statuses", "call_status"), ("deleted_states", "deleted_state")):
            if choice.get(field):
                conds.append(streams.choice_sql(col, list(choice[field]), self._p))
        self.keys.append(key)
        self.cols.append(self.n % ((" FILTER (WHERE %s)" % " AND ".join(conds)) if conds else ""))

    def read(self) -> dict:
        if not self.cols:
            return {}
        row = self.conn.execute(text("SELECT %s FROM %s WHERE %s" % (", ".join(self.cols), self.q.FROM,
                                                                    self.q.where_sql())), self.params).one()
        return {k: int(v or 0) for k, v in zip(self.keys, row)}


def _tile(key, label, count, link, lst, parts, overlap_words=None):
    covered = sum(p["count"] for p in parts)
    overlap = covered - count if parts else 0
    out = {"key": key, "label": label, "count": count, "link": link, "list": lst, "parts": parts,
           "overlap": overlap}
    if overlap:
        out["overlap_words"] = overlap_words % {"n": format(overlap, ",")}
    return out


def _part(key, label, count, link, lst):
    return {"key": key, "label": label, "count": count, "link": link, "list": lst}


def _record_counts(conn, ext, gen) -> dict:
    """{model_type: (top-level records, of them deleted)}: the totals ``type_lists.page`` gives with placement "top"
    and deleted "any" or "only" (the same conditions, one read)."""
    return {r[0]: (int(r[1]), int(r[2])) for r in conn.execute(text(
        "SELECT s.model_type, count(*), count(*) FILTER (WHERE s.deleted_state IN ('Deleted', 'Trash')) FROM "
        "phone_record_summaries s WHERE s.extraction_id = CAST(:e AS uuid) AND s.generation = :g AND s.is_top_level "
        "GROUP BY 1"), {"e": str(ext), "g": gen})}


def _media_counts(conn, case_id, ext) -> dict:
    """{(category, from_chats, deleted, source): files}: the totals ``media.index`` gives for a phone, category,
    ``linked_to_message``, ``deleted`` and ``sources`` (the same base query, one read)."""
    from services.phone import media, media_traits
    media_traits.ensure(conn, case_id, [str(ext)])
    p = {"c": str(case_id)}
    base = media._base(media._where({"phones": [str(ext)]}, p), None, p)
    out = {}
    for cat, chats, deleted, source, n in conn.execute(text(
            "SELECT f.category, c.file_uid IS NOT NULL, coalesce(f.deleted_state, '') IN ('Deleted', 'Trash'), "
            + media.SOURCE_SQL + ", count(*) " + base + " GROUP BY 1, 2, 3, 4"), p):
        out[(cat, bool(chats), bool(deleted), source)] = int(n)
    return out


def _media_sum(m, cats=None, chats=None, deleted=None, source=None) -> int:
    return sum(n for (c, ch, d, so), n in m.items() if (cats is None or c in cats) and (chats is None or ch == chats)
               and (deleted is None or d == deleted) and (source is None or so == source))


# The Media page's kind tabs (pd-media), each with its counts by where the files came from and deleted ones
MEDIA_KINDS = (("all", "All", ("Image", "Video", "Audio")), ("pictures", "Pictures", ("Image",)),
               ("video", "Video", ("Video",)), ("audio", "Audio", ("Audio",)))


def _media_kinds(m, base, ext) -> list:
    """Kind tabs, each with ``sources`` (one per place a file came from, every file in exactly one, so they add up
    to the kind's count) and ``deleted`` (the kind's files the report marks deleted), and each source with its own
    deleted count. Every count opens the Media list with the same filter (``list``), whose length it is."""
    from services.phone.media_traits import SOURCE_WORDS, SOURCES

    def link(cats, source=None, deleted=False):
        return base + "/records/media" + _q([("category", ",".join(cats)), ("source", source),
                                             ("deleted", "only" if deleted else None)])

    def lst(cats, source=None, deleted=False):
        f = {"phones": [ext], "categories": list(cats)}
        if source:
            f["sources"] = [source]
        if deleted:
            f["deleted"] = True
        return {"screen": "media", "filter": f}

    def deleted(cats, source=None):
        n = _media_sum(m, cats, deleted=True, source=source)
        return {"count": n, "link": link(cats, source, True), "list": lst(cats, source, True)}
    out = []
    for key, label, cats in MEDIA_KINDS:
        sources = [{"key": so, "label": SOURCE_WORDS[so], "count": _media_sum(m, cats, source=so),
                    "link": link(cats, so), "list": lst(cats, so), "deleted": deleted(cats, so)} for so in SOURCES]
        out.append({"key": key, "label": label, "categories": list(cats), "count": _media_sum(m, cats),
                    "link": link(cats), "list": lst(cats), "deleted": deleted(cats), "sources": sources})
    return out


def counts(conn, case_id, extraction_id) -> dict:
    ext = str(extraction_id)
    x = _phone(conn, case_id, ext)
    gen = conn.execute(text("SELECT generation FROM phone_interpretation_state WHERE extraction_id = CAST(:e AS uuid)"),
                       {"e": ext}).scalar()
    base, conv = _paths(case_id, ext)
    f = StreamFilter.model_validate({"case_id": str(case_id), "phones": [ext]})

    def sf(**kw):
        return {"screen": "conversations", "filter": dict({"phones": [ext]}, **kw)}

    # what the phone's events hold: every app and every call status, so the parts cover every event
    raw_apps, raw_status = {}, set()
    for kind, app, status in conn.execute(text(
            "SELECT DISTINCT kind, app, CASE WHEN kind = 'call' THEN nullif(call_status, '') END FROM pv_comm_event "
            "WHERE case_id = :c AND extraction_id = CAST(:e AS uuid) AND kind IN ('message', 'call')"),
            {"c": str(case_id), "e": ext}):
        if kind == "message":
            raw_apps.setdefault(_app_base(app), set()).add(app)
        else:
            raw_status.add(status)
    sc = _StreamCounts(conn, f)
    sc.add("messages", kinds=["message"])
    for b, raws in raw_apps.items():
        sc.add(("app", b), kinds=["message"], apps=sorted(raws, key=lambda a: (a is None, a or "")))
    sc.add("calls", kinds=["call"])
    known = {s for _, _, vals in OUTCOMES for s in vals}
    outcomes = [(k, w, vals) for k, w, vals in OUTCOMES] + [
        ("status:%s" % s, s, (s,)) for s in sorted(s for s in raw_status if s not in known)]
    for k, _, vals in outcomes:
        sc.add(("outcome", k), kinds=["call"], call_statuses=list(vals))
    sc.add(("deleted", "message"), kinds=["message"], deleted_states=list(DELETED))
    sc.add(("deleted", "call"), kinds=["call"], deleted_states=list(DELETED))
    got = sc.read()

    tiles = []
    # messages by app
    parts = []
    for b, raws in sorted(raw_apps.items(), key=lambda kv: (-got[("app", kv[0])], kv[0] is None, kv[0] or "")):
        apps = sorted(raws, key=lambda a: (a is None, a or ""))
        n = got[("app", b)]
        if n:
            parts.append(_part("app:%s" % (b or ""), _app_words(b), n,
                               conv + _q([("kinds", "message"), ("apps", _joined(apps))]),
                               sf(kinds=["message"], apps=apps)))
    tiles.append(_tile("messages", "Messages", got["messages"], conv + _q([("kinds", "message")]),
                       sf(kinds=["message"]), parts,
                       "%(n)s messages are recorded by two apps (a text and its copy) and counted under each app; "
                       "Messages counts each once."))
    # calls by outcome
    parts = []
    for k, words, vals in outcomes:
        n = got[("outcome", k)]
        if n:
            parts.append(_part("outcome:%s" % k, words, n,
                               conv + _q([("kinds", "call"), ("call_status", _joined(vals))]),
                               sf(kinds=["call"], call_statuses=list(vals))))
    tiles.append(_tile("calls", "Calls", got["calls"], conv + _q([("kinds", "call")]), sf(kinds=["call"]), parts,
                       "%(n)s calls are recorded twice with different outcomes and counted under each; Calls counts "
                       "each once."))

    recs = _record_counts(conn, ext, gen) if gen is not None else {}

    def rec_link(model, deleted=False):
        return base + "/records/%s" % quote(model, safe="") + _q([("placement", "top"),
                                                                    ("deleted", "only" if deleted else None)])

    def rec_list(model, deleted=False):
        return {"screen": "records", "model_type": model, "placement": "top", "deleted": "only" if deleted else "any"}

    # contacts
    tiles.append(_tile("contacts", "Contacts", recs.get("Contact", (0, 0))[0], rec_link("Contact"),
                       rec_list("Contact"), []))
    # pictures, video, audio: from chats or not
    media = _media_counts(conn, case_id, ext)

    def media_link(cats, chats=None, deleted=None):
        return base + "/records/media" + _q([("category", ",".join(cats)),
                                             ("linked", None if chats is None else "1" if chats else "0"),
                                             ("deleted", "only" if deleted else None)])

    def media_list(cats, chats=None, deleted=None):
        out = {"screen": "media", "filter": {"phones": [ext], "categories": list(cats)}}
        if chats is not None:
            out["filter"]["linked_to_message"] = chats
        if deleted:
            out["filter"]["deleted"] = True
        return out
    for key, cats, label in (("pictures_video", ("Image", "Video"), "Pictures and video"),
                             ("audio", ("Audio",), "Audio and voice notes")):
        parts = []
        for chats, words in ((True, "Sent or received in chats"), (False, "On the phone, not in a chat")):
            n = _media_sum(media, cats, chats)
            if n:
                parts.append(_part("%s:%s" % (key, "chats" if chats else "phone"), words, n,
                                   media_link(cats, chats), media_list(cats, chats)))
        tiles.append(_tile(key, label, _media_sum(media, cats), media_link(cats), media_list(cats), parts))
    # places, web and searches, notes and documents: one part per record type (and documents from the files)
    for key, label, types, files in (("places", "Places", PLACES, ()), ("web", "Web and searches", WEB, ()),
                                     ("notes", "Notes and documents", NOTES, (("Document", "Documents"),))):
        parts = [_part("type:%s" % m, words, recs[m][0], rec_link(m), rec_list(m)) for m, words in types
                 if recs.get(m, (0, 0))[0]]
        parts += [_part("files:%s" % c, words, _media_sum(media, (c,)), media_link((c,)), media_list((c,)))
                  for c, words in files if _media_sum(media, (c,))]
        total = sum(p["count"] for p in parts)
        tiles.append(_tile(key, label, total, parts[0]["link"] if len(parts) == 1 else None,
                           parts[0]["list"] if len(parts) == 1 else None, parts))
    # deleted, recovered: messages and calls from the lists, files, then every other record type with deleted ones
    parts = []
    for kind, words in (("message", "Messages"), ("call", "Calls")):
        n = got[("deleted", kind)]
        if n:
            parts.append(_part("deleted:%s" % kind, words, n,
                               conv + _q([("kinds", kind), ("deleted", "only")]),
                               sf(kinds=[kind], deleted_states=list(DELETED))))
    for cat, words in MEDIA + (("Document", "Documents"),):
        n = _media_sum(media, (cat,), deleted=True)
        if n:
            parts.append(_part("deleted:file:%s" % cat, words, n, media_link((cat,), deleted=True),
                               media_list((cat,), deleted=True)))
    from services.phone.cellebrite_check import READER, _words
    for m, (_, d) in sorted(recs.items(), key=lambda kv: (-kv[1][1], kv[0])):
        if d and m not in COMM_MODELS:
            parts.append(_part("deleted:type:%s" % m, READER.get(m, (_words(m),))[0], d, rec_link(m, True),
                               rec_list(m, True)))
    tiles.append(_tile("deleted", "Deleted, recovered", sum(p["count"] for p in parts), None, None, parts))

    out = {"case_id": str(case_id), "extraction_id": ext, "state": x.state, "tiles": tiles,
           "media": {"kinds": _media_kinds(media, base, ext)}}
    if x.state != "ingested":
        out["partial_words"] = ("These counts are of the part of the report Loupe has read so far."
                                if x.state != "partial" else
                                "These counts are of the part of the report Loupe could read. See Is it complete.")
    return out


# ---- B. shape over time ---------------------------------------------------------------------------------------------

BUSIEST_DAYS = 5
GAP_MIN_DAYS = 3


def shape(conn, case_id, extraction_id) -> dict:
    """Records per day and per week in the case's zone (messages, calls, navigation and places, as Day by day counts
    them: ``chronology.days``), the busiest days, and stretches of ``GAP_MIN_DAYS`` or more days with nothing recorded
    between the first and last day."""
    from services.phone import chronology
    ext = str(extraction_id)
    _phone(conn, case_id, ext)
    base, _ = _paths(case_id, ext)
    d = chronology.days(conn, case_id, [ext])
    kinds = [k["key"] for k in d["kinds"] if k["on"]]

    def day_link(day):
        return base + "/day" + _q([("day", day)])
    days = [{"day": r["day"], "header": r["header"], "count": r["count"],
             "by_kind": {k: r["by_kind"].get(k, 0) for k in kinds}, "link": day_link(r["day"])} for r in d["days"]]
    weeks = {}
    for r in days:
        dd = date.fromisoformat(r["day"])
        wk = dd - timedelta(days=dd.weekday())
        w = weeks.setdefault(wk, {"week": wk.isoformat(), "last_day": (wk + timedelta(days=6)).isoformat(),
                                  "words": "Week of %s" % T.format_day_header(wk), "count": 0,
                                  "by_kind": {k: 0 for k in kinds}, "link": day_link(r["day"])})
        w["count"] += r["count"]
        for k, n in r["by_kind"].items():
            w["by_kind"][k] += n
    week_rows = []
    if weeks:  # every week from the first to the last, empty ones too, so a chart's gaps are true
        wk, last = min(weeks), max(weeks)
        while wk <= last:
            week_rows.append(weeks.get(wk) or {"week": wk.isoformat(), "last_day": (wk + timedelta(days=6)).isoformat(),
                                               "words": "Week of %s" % T.format_day_header(wk), "count": 0,
                                               "by_kind": {k: 0 for k in kinds}, "link": None})
            wk += timedelta(days=7)
    busiest = sorted(days, key=lambda r: (-r["count"], r["day"]))[:BUSIEST_DAYS]
    gaps = []
    for a, b in zip(days, days[1:]):
        da, db = date.fromisoformat(a["day"]), date.fromisoformat(b["day"])
        empty = (db - da).days - 1
        if empty >= GAP_MIN_DAYS:
            first, last = da + timedelta(days=1), db - timedelta(days=1)
            gaps.append({"first_day": first.isoformat(), "last_day": last.isoformat(), "days": empty,
                         "words": "Nothing recorded %s to %s" % (T.format_day_header(first),
                                                                  T.format_day_header(last)),
                         "before": {"day": a["day"], "link": a["link"]}, "after": {"day": b["day"], "link": b["link"]}})
    return {"case_id": str(case_id), "extraction_id": ext, "zone": d["zone"],
            "kinds": [k for k in d["kinds"] if k["on"]], "total": d["total"], "no_time": d["no_time"],
            "no_time_link": day_link("none") if d["no_time"] else None,
            "first_day": days[0]["day"] if days else None, "last_day": days[-1]["day"] if days else None,
            "days": days, "weeks": week_rows, "busiest_days": busiest, "gaps": gaps, "gap_min_days": GAP_MIN_DAYS}


# ---- C. top people --------------------------------------------------------------------------------------------------

TOP_PEOPLE = 10


def people(conn, case_id, extraction_id, limit: int = TOP_PEOPLE) -> dict:
    """The people this phone is in touch with most, the owner left out: each with how the phone saves them, the
    messages and calls with them (each opening that list), and the day of the last one."""
    from services.phone import labels as L
    ext = str(extraction_id)
    _phone(conn, case_id, ext)
    base, conv = _paths(case_id, ext)
    zname = streams.case_zone(conn, case_id)["name"]
    f = StreamFilter.model_validate({"case_id": str(case_id), "phones": [ext]})
    ctx = L.LabelContext(conn, str(case_id), "phone")
    owners = len((ctx.owners.get(ext) or {}).get("keys") or [])
    everyone = streams.participant_list(conn, f, labels_for=limit + owners + 1, ctx=ctx)
    shown = [p for p in everyone["items"] if not p["label"].get("unlabelled") and not p["label"].get("is_owner")]
    if len(shown) < limit and any(p["label"].get("unlabelled") for p in everyone["items"]):
        shown = [p for p in streams.participant_list(conn, f, ctx=ctx)["items"] if not p["label"].get("is_owner")]
    shown = shown[:limit]
    total = sum(1 for p in everyone["items"] if not p["label"].get("is_owner"))
    keys = [p["label"]["identity_key"] for p in shown]
    by_kind = {}
    if keys:
        q, _ = streams._query(conn, f, ctx)
        for k, kind, n in conn.execute(text(
                "WITH m AS (%s) SELECT k, m.kind, count(DISTINCT m.event_uid) FROM (SELECT m.*, %s AS k FROM m JOIN "
                "phone_participations p ON p.record_uid = m.record_uid AND p.generation = m.generation LEFT JOIN "
                "unnest(CAST(:oe AS uuid[]), CAST(:ok AS text[])) AS ok(e, k) ON ok.e = m.extraction_id WHERE %s) m "
                "WHERE k = ANY(CAST(:fx_keys AS text[])) GROUP BY 1, 2"
                % (q.matched_sql(), streams.PARTY_KEY_SQL, streams._shown(f))), dict(q.params, fx_keys=keys)):
            by_kind[(k, kind)] = int(n)
    case_ctx = L.LabelContext(conn, str(case_id), "case")
    items = []
    for p in shown:
        lab, k = p["label"], p["label"]["identity_key"]
        person = case_ctx.label(ext, identity_key=k)
        saved = lab.get("name") if lab.get("name_basis") == "contact_on_this_phone" else None
        msgs, calls = by_kind.get((k, "message"), 0), by_kind.get((k, "call"), 0)
        last = p.get("last_instant")
        who = quote(k, safe="")
        items.append({
            "identity_key": k, "label": lab, "text": L.label_text(person), "saved_as": saved,
            "identifier": (lab.get("identifier") or {}).get("display"),
            "person_linked": person.get("name_basis") == "case_person",
            "events": p["events"], "messages": msgs, "calls": calls, "other": p["events"] - msgs - calls,
            "last_instant": last,
            "last_day": T.format_day_header(T.day_of(last, zname)) if last else None,
            "link": conv + "?tab=people&people=" + who,
            "messages_link": conv + "?kinds=message&people=" + who,
            "calls_link": conv + "?kinds=call&people=" + who,
            "list": {"screen": "conversations", "filter": {"phones": [ext], "participants": [k]}}})
    return {"case_id": str(case_id), "extraction_id": ext, "total": total, "items": items,
            "everyone_link": conv + "?tab=people", "phones": _other_phones(conn, case_id, ext, f, ctx, conv)}


def _other_phones(conn, case_id, ext, f, ctx, conv) -> list:
    """The case's other phones whose owner this phone is in touch with (pd-phone C): per phone, this phone's messages
    and calls with that phone's owner (any of the owner's numbers or accounts, each record once), most messages first.
    A replaced report, and an owner who is this phone's own owner too (two reports of one person's phones), are left
    out. Each count opens its list on this phone; nothing here says what the other phone holds."""
    own = set(ctx.owner_keys(ext))
    live = {str(e) for (e,) in conn.execute(text(
        "SELECT extraction_id FROM pv_extraction WHERE case_id = :c AND state <> 'replaced'"), {"c": str(case_id)})}
    pk, pe = [], []
    for other, o in ctx.owners.items():
        if other == ext or other not in live:
            continue
        for k in o.get("keys") or []:
            if k not in own:
                pk.append(k)
                pe.append(other)
    if not pk:
        return []
    q, _ = streams._query(conn, f, ctx)
    got = {}
    for e, kind, n in conn.execute(text(
            "WITH m AS (%s) SELECT op.e, m.kind, count(DISTINCT m.event_uid) FROM (SELECT m.*, %s AS k FROM m JOIN "
            "phone_participations p ON p.record_uid = m.record_uid AND p.generation = m.generation LEFT JOIN "
            "unnest(CAST(:oe AS uuid[]), CAST(:ok AS text[])) AS ok(e, k) ON ok.e = m.extraction_id WHERE %s) m "
            "JOIN unnest(CAST(:fx_pk AS text[]), CAST(:fx_pe AS text[])) AS op(k, e) ON op.k = m.k GROUP BY 1, 2"
            % (q.matched_sql(), streams.PARTY_KEY_SQL, streams._shown(f))), dict(q.params, fx_pk=pk, fx_pe=pe)):
        got.setdefault(e, {})[kind] = int(n)
    out = []
    for e, by in got.items():
        keys = [k for k, x in zip(pk, pe) if x == e]
        who = _joined(keys)
        out.append({"extraction_id": e, "owner_keys": keys, "messages": by.get("message", 0),
                    "calls": by.get("call", 0),
                    "messages_link": conv + _q([("kinds", "message"), ("people", who)]),
                    "calls_link": conv + _q([("kinds", "call"), ("people", who)]),
                    "list": {"screen": "conversations",
                             "filter": {"phones": [ext], "participants": keys, "kinds": ["message"]}}})
    out.sort(key=lambda r: (-r["messages"], -r["calls"], r["extraction_id"]))
    return [r for r in out if r["messages"] or r["calls"]]


# ---- D. completeness ------------------------------------------------------------------------------------------------

def _stop_words(stop, entry, reader_name) -> str | None:
    if not stop:
        return None
    line = format(int(stop["line"]), ",") if stop.get("line") else "?"
    if reader_name and entry:
        return ("Reading stopped at line %s of the report, inside entry %s of its %s records, which Loupe could "
                "not read to the end." % (line, format(entry, ","), reader_name))
    return "Reading stopped at line %s of the report, at a part Loupe could not read." % line


def _extracted_day(value, zname):
    """The extraction's start, as the report's header writes it ("06/15/2024 09:30:00 AM +00:00"), as a day."""
    if not value:
        return None
    from dateutil import parser
    try:
        at = parser.parse(value)
    except (ValueError, OverflowError):
        return None
    if at.tzinfo is None:
        return None
    return T.format_day_header(T.day_of(at.isoformat(), zname))


def completeness(conn, case_id, extraction_id) -> dict:
    """The report beside Loupe by Reader's own category names (lx-phonecheck's table), with the answer first: read
    in full or not, and for a partly read report where reading stopped, how much was read and the dates most likely
    missing after the stop."""
    import re
    from services.phone import cellebrite_check as C
    ext = str(extraction_id)
    x = _phone(conn, case_id, ext)
    t = C.table(conn, case_id, ext)
    if t is None:
        raise NotFound(ext)
    flags = conn.execute(text("SELECT flags FROM phone_extractions WHERE id = CAST(:e AS uuid)"), {"e": ext}).scalar()
    stop = (flags or {}).get("incomplete_source")
    rows = []
    for r in t["rows"]:
        if r["same"]:
            state, words = "same", "Same"
        elif r["kept"] < r["report"]:
            state, words = "fewer", "%s fewer" % format(r["report"] - r["kept"], ",")
        else:
            state, words = "more", "%s more" % format(r["kept"] - r["report"], ",")
        rows.append(dict(r, state=state, state_words=words))
    out = {"case_id": str(case_id), "extraction_id": ext, "whole": t["whole"], "line": t["line"],
           "records_report": t["records_report"], "records_kept": t["records_kept"], "rows": rows,
           "files": t["files"], "differences": t["differences"], "queued": t["queued"],
           "report_counted": "The report's own count of each record type, read from its text by Loupe's counter, "
                             "independent of what Loupe kept.",
           "stop": None}
    if not t["whole"]:
        typ = None
        m = re.search(r"model(?:Type)?\[([^\]]+)\]", (stop or {}).get("open_path") or "")
        if m:
            typ = m.group(1)
        reader = C.READER.get(typ, (C._words(typ),))[0] if typ else None
        kept_of_type = next((r["kept"] for r in rows if r["model_type"] == typ), 0)
        # the entry reading stopped in is kept as a partial record when part of it was read
        cut_kept = bool(typ) and bool(conn.execute(text(
            "SELECT 1 FROM phone_records WHERE extraction_id = CAST(:e AS uuid) AND model_type = :t AND is_partial "
            "LIMIT 1"), {"e": ext, "t": typ}).scalar())
        entry = (kept_of_type if cut_kept else kept_of_type + 1) if typ else None
        last = conn.execute(text(
            "SELECT max(first_instant) FROM phone_record_summaries s JOIN phone_interpretation_state st ON "
            "st.extraction_id = s.extraction_id AND st.generation = s.generation WHERE s.extraction_id = "
            "CAST(:e AS uuid) AND s.has_time"), {"e": ext}).scalar()
        zname = streams.case_zone(conn, case_id)["name"]
        from services.phone import identities, readings
        ext_start = _extracted_day(readings._first(identities.header_items(conn, ext),
                                                   ("DeviceInfoExtractionStartDateTime",)), zname)
        out["stop"] = {
            "line": (stop or {}).get("line"), "column": (stop or {}).get("column"),
            "document": (stop or {}).get("document"), "record_type": typ, "reader_name": reader,
            "entry": entry, "entry_kept_in_part": cut_kept,
            "words": _stop_words(stop, entry, reader),
            "records_read": t["records_kept"], "files_read": t["files"]["kept"],
            "last_read_instant": T.iso(last),
            "last_read_day": T.format_day_header(T.day_of(T.iso(last), zname)) if last else None,
            "extracted": ext_start,
            "missing_words": _missing_words(
                T.format_day_header(T.day_of(T.iso(last), zname)) if last else None, ext_start),
            "means": ("Until it is read again, finding nothing on this phone after %s does not mean nothing "
                      "happened." % (T.format_day_header(T.day_of(T.iso(last), zname)) if last else "that point")),
        }
    out["state"] = x.state
    for r in out["rows"]:
        r["why"] = _row_why(r, out)
        if out["stop"] and r["model_type"] == out["stop"]["record_type"]:
            r["state"], r["state_words"] = "stopped", "Reading stopped in entry %s" % format(out["stop"]["entry"] or 0, ",")
        elif not out["whole"] and r["state"] == "same":
            r["state_words"] = "Same, up to the stop"
    out["answer"] = _answer(out)
    out["again"] = _again(conn, ext, out)
    at = conn.execute(text("SELECT captured_at FROM phone_extractions WHERE id = CAST(:e AS uuid)"), {"e": ext}).scalar()
    out["counted_words"] = ("\u201cIn the report\u201d is the report's own count of each category, the count Cellebrite "
                            "Reader shows, read from the report's text. Loupe counted it%s." % (
                                (" on %s" % T.format_full(at, zname_of(conn, case_id))) if at else ""))
    return out


def zname_of(conn, case_id):
    return streams.case_zone(conn, case_id)["name"]


def _missing_words(last_day, extracted) -> str:
    """What is most likely missing after the stop, by date; never a count (the report's counter stops there too)."""
    if last_day and extracted and last_day == extracted:
        when = "The latest record read is from %s, the day the phone was extracted." % last_day
    elif last_day and extracted:
        when = "The missing records are most likely from %s to %s, the day the phone was extracted." % (
            last_day, extracted)
    elif last_day:
        when = "The latest record read is from %s; the missing records are most likely from after it." % last_day
    else:
        when = "Loupe read no dated record before the stop, so the missing records could be from any day."
    return ("Everything after that point is missing here. %s How many are missing is not known until it is read "
            "again." % when)


def _row_why(r, out) -> str | None:
    """The "Why, and what to do" cell: nothing for a category that matches and opens in full; else the reason."""
    if r["state"] != "same":
        gap = abs(r["report"] - r["kept"])
        return ("The report holds %s; Loupe kept %s, %s %s. Loupe read this category wrongly: your system owner "
                "sees it on Set up." % (format(r["report"], ","), format(r["kept"], ","), format(gap, ","),
                                        "fewer" if r["kept"] < r["report"] else "more"))
    reason = r.get("reason") or ""
    rest = reason.split(". ", 1)[1] if ". " in reason else ""
    if rest in ("", "Each one opens from the link.", "Each one is in Conversations."):
        return None
    return rest


def _answer(out) -> dict:
    """The answer first, as one headline with numbers, then what is missing and what it means (COMMON rule 4: never
    "complete" unless it is)."""
    n = lambda v: format(int(v or 0), ",")  # noqa: E731
    files = out["files"]
    if not out["whole"]:
        st = out["stop"] or {}
        return {"state": "partly",
                "headline": "Partly read. Loupe holds the %s records and %s files read before the report stopped; "
                            "the rest of the report is not in Loupe." % (n(out["records_kept"]), n(files["kept"])),
                "detail": " ".join(w for w in (st.get("words"), st.get("missing_words")) if w),
                "means": st.get("means")}
    fewer = sum(r["report"] - r["kept"] for r in out["rows"] if r["kept"] < r["report"])
    more = sum(r["kept"] - r["report"] for r in out["rows"] if r["kept"] > r["report"])
    if not out["differences"]:
        return {"state": "complete",
                "headline": "Complete. Every record (%s) and every file (%s) the report lists is in Loupe." % (
                    n(out["records_kept"]), n(files["kept"])), "detail": None, "means": None}
    bits = []
    if fewer:
        bits.append("%s of the report's %s records are not in Loupe" % (n(fewer), n(out["records_report"])))
    if more:
        bits.append("Loupe holds %s records the report does not list" % n(more))
    if not files["same"]:
        bits.append("the report lists %s files and Loupe holds %s" % (n(files["report"]), n(files["kept"])))
    head = "; ".join(bits)
    return {"state": "differs", "headline": "Not complete. %s." % (head[0].upper() + head[1:]),
            "detail": "Each category that differs is marked in the table below with the reason.",
            "means": ("Until this is fixed, finding nothing in a category marked below does not mean the phone held "
                      "nothing of that kind.") if fewer else None}


def _again(conn, ext, out) -> dict | None:
    """Reading the report again: offered when the reading was made by an earlier reader (read_again.check); else why
    it would not help. A reading that stops on a fault in the report stops at the same place every time: the parser
    cannot go on past a broken entry, and skipping it would mean guessing where it ends (pd-trust STATUS C)."""
    if out["whole"]:
        return None
    from services.phone import read_again
    v = read_again.check(conn, ext)
    if v["can"]:
        return {"can": True, "button": "Read it again",
                "words": "An earlier version of Loupe's reader made this reading; the current one reads past more "
                         "faults. The reading in use stays until the new one is ready, and is kept after."}
    if v["why"] == read_again.SAME_READER:
        words = ("Reading it again would stop at the same place: Loupe cannot read past this entry or skip it "
                 "safely. Your system owner sees this on Set up.")
    else:
        words = v["why"]
    return {"can": False, "button": None, "words": words, "why": v["why"]}


# ---- E. owner clues -------------------------------------------------------------------------------------------------

def owner(conn, case_id, extraction_id) -> dict:
    """Whose phone: a person's decision with who and when, else Loupe's suggestion marked as one, and every clue with
    its source: accounts, app profile names, the device's own names and numbers, the production folder and file, and
    the owner's number as other phones of the case save it."""
    from services.phone import identities, overview as OV, readings
    ext = str(extraction_id)
    x = _phone(conn, case_id, ext)
    zname = streams.case_zone(conn, case_id)["name"]

    def day(v):
        return T.format_day_header(T.day_of(v, zname)) if v else None
    own = identities.owner(conn, ext)
    keys = [c["identity_key"] for c in own["candidates"] if c["identity_key"]]
    shown = {r[0]: r[1] for r in conn.execute(text(
        "SELECT identity_key, value_display FROM phone_identities WHERE case_id = :c AND identity_key = ANY(:k)"),
        {"c": str(case_id), "k": keys})} if keys else {}
    block = OV.owner_block(conn, case_id, ext, own, shown, day)
    items = identities.header_items(conn, ext)
    row = conn.execute(text(
        "SELECT c.original_name, c.evidence_file_id FROM phone_extractions e LEFT JOIN phone_extraction_containers c "
        "ON c.id = e.first_container_id WHERE e.id = :e"), {"e": ext}).one()
    cl = OV.clues(conn, case_id, ext, items, row.original_name)
    clues = []
    for a in cl["accounts"]:
        src = ("Device information" if a["where"].startswith("Device information") else
               "Messages it sent" if a["where"].startswith("Sends") else "Accounts")
        clues.append({"kind": "account", "what": a["what"], "value": a["value"], "source": src,
                      "where": a["where"]})
    for dname in cl["device_names"]:
        clues.append({"kind": "device_name", "what": dname["what"], "value": dname["value"],
                      "source": "Device information", "where": "Device information in the report"})
    for n in cl["numbers"]:
        clues.append({"kind": "number", "what": "The phone's own number", "value": n, "source": "Device information",
                      "where": "Device information in the report"})
    folder = OV.folder_path(conn, row.evidence_file_id)
    if folder:
        clues.append({"kind": "folder", "what": "Production folder", "value": folder, "source": "The production",
                      "where": "The folder the report arrived in"})
    if row.original_name:
        clues.append({"kind": "file_name", "what": "Report file", "value": row.original_name,
                      "source": "The production", "where": "The name of the file the report came in"})
    # the owner's number (a person's choice, else Loupe's) as the other phones of the case save it
    number_key = ((own.get("decided") or {}).get("identity_keys") or [None])[0] or \
        (own.get("computed") or {}).get("identity_key")
    if number_key:
        labels = readings.phone_labels(conn, case_id)
        for other, name in conn.execute(text(
                "SELECT n.extraction_id, n.name FROM phone_identity_names n JOIN phone_identities i ON i.id = "
                "n.identity_id JOIN phone_interpretation_state st ON st.extraction_id = n.extraction_id AND "
                "st.generation = n.generation JOIN phone_extractions e ON e.id = n.extraction_id AND e.standing = "
                "'active' WHERE i.case_id = :c AND i.identity_key = :k AND n.extraction_id <> CAST(:e AS uuid) AND "
                "n.is_phone_name ORDER BY n.occurrences DESC, n.name"), {"c": str(case_id), "k": number_key, "e": ext}):
            clues.append({"kind": "saved_elsewhere", "what": "Saved on %s as" % labels.get(str(other), "another phone"),
                          "value": name, "source": "Other phones in this case",
                          "where": "%s's contacts" % labels.get(str(other), "Another phone"),
                          "phone": str(other)})
    person = block["set_by_person"]
    return {"case_id": str(case_id), "extraction_id": ext,
            "confirmed": ({"name": person["name"], "number": person["number"], "by": person["by"], "on": person["at"],
                           "reason": person["reason"]} if person else None),
            "suggested": block["suggested"], "suggested_number": block["suggested_number"],
            "suggested_words": "Suggested by Loupe, not confirmed" if (block["suggested"] or block["suggested_number"])
            and not person else None,
            "clues": clues, "clues_total": len(clues) - len(cl["accounts"]) + cl["accounts_total"],
            "clues_cut_words": ("%s more accounts are on Set up." % format(cl["accounts_total"] - len(cl["accounts"]), ",")
                                if cl["accounts_total"] > len(cl["accounts"]) else None),
            "app_entries_total": cl["app_entries_total"],
            "set_link": "/cases/%s/phones/%s#set-owner" % (case_id, ext), "state": x.state}


def attachments(conn, case_id, extraction_id) -> dict:
    """The files this phone's messages refer to, by whether Loupe shows each and, when not, why (the call notes of
    13 Dec): deleted on the phone, not in the report, or a file the report includes that Loupe did not read. The last
    is Loupe's fault and part of the completeness check. Its own section: on the largest live phones it took 8 to 43 s
    cold (13 Dec, load 30), and the completeness answer does not wait for it."""
    from services.phone import attachment_absence as AB
    ext = str(extraction_id)
    x = _phone(conn, case_id, ext)
    c = AB.phone_counts(conn, case_id, ext)
    return {"case_id": str(case_id), "extraction_id": ext, "state": x.state, **c,
            "words": AB.completeness_words(c), "labels": AB.LABELS,
            "complete": c["not_read"] == 0}


BUILDERS = {"counts": counts, "shape": shape, "people": people, "completeness": completeness, "owner": owner,
            "attachments": attachments}


def section(conn, case_id, extraction_id, name) -> dict:
    if name not in BUILDERS:
        raise KeyError(name)
    return BUILDERS[name](conn, case_id, extraction_id)
