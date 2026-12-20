"""Loupe-wide search (03 section 11): every group's exact total, its first hits, and pages of the rest.

Groups: ``messages``, ``calls``, ``emails`` (phone communications; the same filter Conversations runs, so a group's
total is the Conversations total for that text, S-4), ``people`` (phone identities and their names, and the case's
people), ``records`` (other phone records with text), ``documents`` (document texts and transcripts). Text is
matched after folding the query and the text with 02's ``fold`` (S-1, S-2); ``exact`` turns folding off. A query
that is mostly digits also finds identities whose digits contain it (S-3). Queries under 3 characters search
identifiers only (11.6). Snippets are cut from the original text, and the match inside a snippet is the original
characters, found through the folded-to-original map (S-5).

``payments`` is the case's ledger rows by description, counterparty or amount, with money totals per currency
(services/search/payments.py); each hit cites its row by ``txn://``.

``machine_text`` is text read from phone photos and audio on request (OCR and transcripts, 03 8.3), and machine
translations of messages and transcripts (05 17.5): its own group, always labelled machine-generated with the model
that made it, a translation citing its original. Media nobody asked to read is not searched, and the response says
so.
"""
from __future__ import annotations

import re
from collections import defaultdict
import uuid

from sqlalchemy import text

from services.phone import fold as F
from services.phone import labels as L
from services.phone import streams
from services.phone import time_display as T
from services.phone.derive import IN_USE_ORDER
from services.search import document_folds, number_words
from loupe_licence.points import search as licence_search

GROUPS = ("messages", "calls", "emails", "people", "records", "documents", "machine_text", "payments", "production_numbers")
COMM_KINDS = {"messages": ["message", "chat_activity"], "calls": ["call", "voicemail"], "emails": ["email"]}
FIRST = 20
MAX_PAGE = 200
MIN_TEXT = 3
SNIPPET = 60
NOT_SEARCHED = [{"group": "media", "reason": "Photos, audio and video are searched only where someone asked on the "
                   "Media screen for their text to be read or transcribed."}]
SHORT = "Type at least 3 letters."


class SearchError(ValueError):
    pass


# A code of letters and digits ("E-7", "E7", "7B", "A/1"): exhibit, item and room labels are this short. Searched as
# a substring its fold ("e 7") is inside "page 7" and "use 7" (157 documents on the demo case, the discovery index
# not among the first); searched as whole tokens it finds the label itself. Shorter than MIN_TEXT it was refused.
_CODE = re.compile(r"^(?=.*[^\W\d_])(?=.*\d)[^\W_]+(?:[-/.#: ]?[^\W_]+)*$")


def is_code(q) -> bool:
    """A short query that is a code of letters and digits (``_CODE``), at most 12 characters as typed."""
    q = (q or "").strip()
    return len(q) <= 12 and bool(_CODE.match(q))


def is_short(q, exact=False) -> bool:
    """Too short to search: under MIN_TEXT letters and digits after folding, unless it is a code (``is_code``)."""
    return len(F.fold(q, exact=exact).replace(" ", "")) < MIN_TEXT and not is_code(q)


def whole_tokens(q, exact=False) -> bool:
    """Whether the folded query is matched only as whole tokens: a code shorter than MIN_TEXT."""
    return not exact and is_code(q) and len(F.fold(q).replace(" ", "")) < MIN_TEXT


def like_sql(col, q, add, exact=False) -> str:
    """``col`` (a folded column) holds the folded query; for ``whole_tokens`` with a space or the text's edge on
    each side. ``add(value)`` returns the placeholder of a new parameter. A whole-token query has no substring test:
    the trigrams of one-character words ("e", "7") are in nearly every row, so a trigram index on ``col`` narrowed
    nothing and the search read every case's text (E-7 on the demo case: 92 s for messages against 1.3 s for "tow").
    The padded test cannot use that index, so only the case's own rows are read."""
    fq = F.fold(q)
    if whole_tokens(q, exact):
        return "(' ' || %s || ' ') LIKE %s" % (col, add("% " + _like(fq)[1:-1] + " %"))
    return "%s LIKE %s" % (col, add(_like(fq)))


def find_folded(folded, q) -> int:
    """Where the folded query starts in folded text, as ``like_sql`` matches it; -1 when absent."""
    fq = F.fold(q)
    if not whole_tokens(q):
        return folded.find(fq)
    # the padded text is one character longer at the front, and the match starts one character before the token
    return (" %s " % folded).find(" %s " % fq)


def _like(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _digits(q):
    d = re.sub(r"\D", "", q)
    return d if len(d) >= 4 and len(d) >= 0.6 * len(re.sub(r"\s", "", q)) else None


def snippet(original, query, exact=False):
    """``{before, match, after}`` from ``original`` around the first match of ``query`` (folded the same way), or
    None. The match is the original characters (S-5)."""
    if not original:
        return None
    fq = F.fold_with_map(query, exact=exact)[0]
    if not fq:
        return None
    # folded piece by piece up to the first match: a long email is not folded whole for a snippet near its start
    folded, starts = "", []
    for piece, at_ in F.iter_fold_with_map(original, exact=exact):
        before = len(folded)
        folded += piece
        starts.extend(at_)
        at = folded.find(fq, max(0, before - len(fq) + 1))
        if at >= 0:
            s, e = starts[at], starts[at + len(fq) - 1] + 1
            return _cut(original, s, e)
    if not exact:  # a number typed one way, stored another (number_words)
        at = number_words.span(original, number_words.number_digits(query))
        if at:
            return _cut(original, *at)
    return None


def _cut(original, s, e):
    b0 = max(0, s - SNIPPET)
    a1 = min(len(original), e + SNIPPET)
    sp = re.compile(r"\s+")
    return {"before": ("…" if b0 > 0 else "") + sp.sub(" ", original[b0:s]), "match": original[s:e],
            "after": sp.sub(" ", original[e:a1]) + ("…" if a1 < len(original) else "")}


# ---- phone communications -------------------------------------------------------------------------------------------

def _comm_filter(case_id, group, q, exact, phones, start, end, translations=False):
    from services.phone.filters import StreamFilter
    body = {"case_id": str(case_id), "kinds": COMM_KINDS[group],
            "text": {"query": q, "exact_characters": exact, "translations": translations}}
    if phones:
        body["phones"] = phones
    if start:
        body["from_instant"] = start
    if end:
        body["to_instant"] = end
    return StreamFilter.model_validate(body)


def _comm(conn, case_id, group, q, exact, phones, start, end, offset, limit, ctx, translations=False):
    f = _comm_filter(case_id, group, q, exact, phones, start, end, translations)
    total = streams.shown_count(conn, f)
    if not total or not limit:
        return total, []
    qy, _ = streams._query(conn, f)
    qy.params.update({"lim": limit, "off": offset})
    rows = conn.execute(text(
        "WITH m AS (%s) SELECT event_uid, record_uid, extraction_id, thread_key, kind, app, sort_instant, body, subject "
        "FROM m WHERE copy_rank = 1 ORDER BY sort_instant NULLS LAST, event_uid LIMIT :lim OFFSET :off"
        % qy.matched_sql()), qy.params).fetchall()
    return total, comm_hits(conn, rows, q, exact, ctx)


def comm_hits(conn, rows, q, exact, ctx):
    """Hits from matched stream rows (event_uid, record_uid, extraction_id, thread_key, kind, app, sort_instant, body,
    subject), with their snippets and senders."""
    senders = _senders(conn, [r.event_uid for r in rows], ctx)
    sides = _sides(conn, [r.event_uid for r in rows], ctx)
    english = _english(conn, ctx, [r.event_uid for r in rows if r.body])
    zone = ctx["zone"]
    out = []
    for r in rows:
        en = english.get(str(r.event_uid))
        matched_in = "words"
        snip = snippet(r.body, q, exact) or snippet(r.subject, q, exact)
        if snip is None and en is not None:  # found through its English (UXP-04): a message, the English marked
            snip = snippet(en["text"], q, exact)
            if snip is not None:
                matched_in = "english"
                en = dict(en, snippet=snip)
        if snip is None:  # the match is in an attachment's name or another field of the record (a party's name)
            matched_in = "record"
            snip = snippet(_record_text(conn, r.record_uid, q, exact), q, exact) or {
                "before": "", "match": "", "after": (r.body or r.subject or "")[:2 * SNIPPET]}
        phone = ctx["phones"].get(str(r.extraction_id), "Phone")
        out.append({
            "kind": r.kind, "title": "%s %s %s" % (phone, r.app or "", r.kind or ""), "snippet": snip,
            "phone_label": phone, "time": T.format_row(r.sort_instant, zone) if r.sort_instant else None,
            "instant": T.iso(r.sort_instant), "day": day_of(r.sort_instant, zone),
            "participants": senders.get(r.event_uid, []), "app": r.app,
            # who wrote to whom, as Conversations labels them, and the message's English when it has one
            "sender": sides.get(str(r.event_uid), {}).get("from"), "receivers": sides.get(str(r.event_uid), {}).get("to", []),
            # the words people wrote, when the match is not in them: found through the English or another field
            "body": (r.body or r.subject) if matched_in != "words" else None, "english": en, "matched_in": matched_in,
            "record_uid": str(r.record_uid), "evidence_file_id": None,
            "open": {"screen": "conversations", "params": {"phone": str(r.extraction_id), "thread": r.thread_key,
                                                           "event": str(r.event_uid), "q": q,
                                                           "exact": exact}}})
    return out


# a record's own text and its child records' text, each read through the record_uid index (an OR of the two made
# Postgres read every phone text of every case, about 245 ms per hit on live)
RECORD_TEXT_SQL = ("SELECT t.value FROM pv_text t WHERE t.record_uid = :u AND NOT t.is_sensitive UNION ALL SELECT "
                   "t.value FROM pv_text t JOIN pv_record s ON s.record_uid = t.record_uid WHERE s.parent_record_uid = "
                   ":u AND NOT t.is_sensitive")


def _record_text(conn, record_uid, q, exact):
    fq = F.fold(q, exact=exact)
    digits = None if exact else number_words.number_digits(q)
    for (v,) in conn.execute(text(RECORD_TEXT_SQL), {"u": record_uid}):
        if v and (fq in F.fold(v, exact=exact) or (digits and number_words.span(v, digits))):
            return v
    return None


def _senders(conn, event_uids, ctx):
    if not event_uids:
        return {}
    out = {}
    for r in conn.execute(text(
            "SELECT event_uid, extraction_id, identity_key, name_in_record, identifier_raw FROM pv_comm_party WHERE "
            "event_uid = ANY(:u) AND role IN ('sender', 'caller', 'from') ORDER BY event_uid, participation_uid"),
            {"u": event_uids}):
        lab = ctx["labels"].label(str(r.extraction_id), identity_key=r.identity_key, name_in_record=r.name_in_record,
                                  identifier_raw=r.identifier_raw)
        out.setdefault(r.event_uid, []).append(lab)
    return out


def _sides(conn, event_uids, ctx):
    """``{event_uid: {"from": label, "to": [labels]}}``: the sender and receivers of each message or call by the roles
    Conversations reads (``streams.build_rows``): a sender role, else a receiver role, else a party of an event with
    no sender is a receiver."""
    if not event_uids:
        return {}
    by = defaultdict(list)
    for r in conn.execute(text(
            "SELECT event_uid, extraction_id, identity_key, role, implied_role, name_in_record, identifier_raw, "
            "is_phone_owner FROM pv_comm_party WHERE event_uid = ANY(CAST(:u AS uuid[])) ORDER BY event_uid, "
            "participation_uid"), {"u": [str(u) for u in event_uids]}):
        by[str(r.event_uid)].append(r)
    out = {}
    for uid, ps in by.items():
        def lab(p):
            return ctx["labels"].label(str(p.extraction_id), identity_key=p.identity_key, name_in_record=p.name_in_record,
                                       identifier_raw=p.identifier_raw, is_phone_owner=p.is_phone_owner, role=p.role)
        senders = [p for p in ps if p.role in L.SENDER_ROLES or p.implied_role in ("sender", "caller")]
        recips = [p for p in ps if p.role in L.RECIPIENT_ROLES or p.implied_role in ("recipient", "callee")]
        others = [p for p in ps if p not in senders and p not in recips]
        out[uid] = {"from": lab(senders[0]) if senders else None,
                    "to": [lab(p) for p in recips] or ([lab(p) for p in others] if not senders else [])}
    return out


def _english(conn, ctx, event_uids):
    """``{event_uid: {text, machine, origin, language, label}}``: each message's English, the translation shown under
    it in Conversations (``translate.latest_for``), when it translated the text in effect now. A person's correction
    is the text; ``machine`` says whether a model's reading is what is shown."""
    from services.phone import translate
    if not event_uids:
        return {}
    out = {}
    for uid, t in translate.latest_for(conn, ctx["labels"].case_id, "message", event_uids).items():
        if t["state"] != "done" or t["outcome"] != "translated" or t["stale"] or not t["effective_text"]:
            continue
        out[uid] = {"text": t["effective_text"], "machine": t["machine_generated"], "origin": t["origin"],
                    "language": t["detected_language_name"], "label": t["label"],
                    "machine_text": t["text"] if not t["machine_generated"] else None}
    return out


# ---- people -----------------------------------------------------------------------------------------------------------

def _could_hold(col, fq, exact, p, key):
    """SQL true for every ``col`` whose fold holds ``fq``, so only those are read and folded in Python (the exact test
    stays ``fold``'s). For an ASCII query: a value of printable ASCII folds as Postgres ``lower`` with every run of
    other characters one space (``fold``'s table for those characters), and a value with any other character always
    passes. None when the query is not ASCII (every value is then read)."""
    if not fq or not fq.isascii():
        return None
    p[key] = fq
    folded = "lower(%s)" % col if exact else "btrim(regexp_replace(lower(%s), '[^a-z0-9]+', ' ', 'g'))" % col
    return "(%s ~ '[^\\x20-\\x7e]' OR position(:%s in %s) > 0)" % (col, key, folded)


def _people(conn, case_id, q, exact, short, offset, limit):
    fq = F.fold(q, exact=exact)
    digits = _digits(q)
    p = {"c": case_id}
    name_cond = None if short else _could_hold("name", fq, exact, p, "fq")
    if name_cond is None:
        id_where = ""
    else:
        # the identities a name, the shown value or the digits could match: the rest cannot be a hit below
        shown_cond = _could_hold("value_display", fq, exact, p, "fq")
        ors = [shown_cond, "identity_key IN (SELECT identity_key FROM pv_identity_name WHERE case_id = :c AND %s)"
               % name_cond]
        if digits:
            p["digits"] = digits
            ors.append("position(:digits in regexp_replace(coalesce(value_normalised, ''), '\\D', '', 'g')) > 0")
        id_where = " AND (%s)" % " OR ".join(ors)
    ids = conn.execute(text(
        "SELECT identity_key, kind, value_display, value_normalised, sighting_count, person_id FROM pv_identity "
        "WHERE case_id = :c%s ORDER BY identity_key" % id_where), p).fetchall()
    names = {}
    name_sql = "SELECT DISTINCT identity_key, name FROM pv_identity_name WHERE case_id = :c"
    if id_where:
        name_sql += " AND identity_key = ANY(:keys)"
        p["keys"] = [r.identity_key for r in ids]
    for key, name in conn.execute(text(name_sql), p):
        names.setdefault(key, []).append(name)
    found = []
    for r in ids:
        own = names.get(r.identity_key, [])
        if short:
            hit = q.strip().lower() in (r.value_normalised.lower(), r.value_display.lower())
        else:
            hit = any(fq in F.fold(v, exact=exact) for v in [r.value_display, *own] if v)
        if not hit and digits:
            hit = digits in re.sub(r"\D", "", r.value_normalised or "")
        if hit:
            shown = sorted(own, key=lambda n: (F.fold(n), n))
            found.append({"kind": "identity", "title": shown[0] if shown else r.value_display,
                          "snippet": {"before": "", "match": r.value_display, "after": ""},
                          "identity_key": r.identity_key, "names": shown[:5], "sightings": int(r.sighting_count),
                          "record_uid": None, "evidence_file_id": None,
                          "open": {"screen": "people", "params": {"people": r.identity_key}}})
    if not short:
        for pid, name in conn.execute(text(
                "SELECT id, display_name FROM case_profiles WHERE case_id = :c AND profile_type = 'person' "
                "ORDER BY display_name, id"), {"c": case_id}):
            if fq in F.fold(name, exact=exact):
                found.append({"kind": "person", "title": name, "snippet": snippet(name, q, exact),
                              "person_id": str(pid), "record_uid": None, "evidence_file_id": None,
                              "open": {"screen": "dossier", "params": {"id": str(pid)}}})
    found.sort(key=lambda h: (F.fold(h["title"]), h["title"], h.get("identity_key") or h.get("person_id") or ""))
    return len(found), found[offset:offset + limit]


# ---- other phone records ------------------------------------------------------------------------------------------------

MASK = "••••"


def records_match(q, exact, p):
    """The text condition for other phone records, its parameters added to ``p``. Sensitive values (passwords,
    cookies, typed words, card numbers; 05 section 3.8) are compared inside the backend and only on their whole
    value, and their hits are shown masked (``records_items``), so a search never shows or spells one out."""
    p.update({"q": F.fold(q, exact=True), "like": _like(F.fold(q)), "whole": F.fold(q, exact=exact)})
    if exact:
        plain, hidden = "position(:q in lower(t.value)) > 0", "lower(t.value) = :whole"
    else:
        plain, hidden = "t.value_folded LIKE :like", "t.value_folded = :whole"
        if whole_tokens(q):
            p["wlike"] = "% " + p["like"][1:-1] + " %"
            plain = "(' ' || t.value_folded || ' ') LIKE :wlike"  # no trigram test: see like_sql
        number = number_words.sql("t.value_folded", q, lambda v: p.setdefault("digits", v) and ":digits")
        if number:
            plain = "(%s OR %s)" % (plain, number)
    return "((NOT t.is_sensitive AND %s) OR (t.is_sensitive AND %s))" % (plain, hidden)


def records_sql(cond):
    # undated records stay in a dated search, as undated messages do in Conversations (include_no_time)
    return ("FROM pv_text t JOIN pv_record r ON r.record_uid = t.record_uid WHERE t.case_id = :c AND %s "
            "AND (CAST(:p AS uuid[]) IS NULL OR t.extraction_id = ANY(CAST(:p AS uuid[]))) "
            "AND (r.first_instant IS NULL OR ((CAST(:a AS timestamptz) IS NULL OR r.first_instant >= CAST(:a AS "
            "timestamptz)) AND (CAST(:b AS timestamptz) IS NULL OR r.first_instant <= CAST(:b AS timestamptz)))) "
            "AND NOT EXISTS (SELECT 1 FROM pv_comm_event e WHERE e.record_uid = t.record_uid OR "
            "e.record_uid = r.parent_record_uid OR e.record_uid = r.root_record_uid)" % cond)


def _records(conn, case_id, q, exact, phones, offset, limit, ctx, start=None, end=None):
    p = {"c": case_id, "p": phones or None, "a": start, "b": end}
    sql = records_sql(records_match(q, exact, p))
    total = int(conn.execute(text("SELECT count(DISTINCT t.record_uid) " + sql), p).scalar() or 0)
    if not total or not limit:
        return total, []
    p.update({"lim": limit, "off": offset})
    rows = conn.execute(text(
        "SELECT DISTINCT ON (r.first_instant, t.record_uid) t.record_uid, t.extraction_id, r.model_type, "
        "r.first_instant, r.deleted_state, t.value, t.is_sensitive, t.field_path, t.value_index " + sql
        + " ORDER BY r.first_instant NULLS LAST, t.record_uid, t.is_sensitive, t.field_path LIMIT :lim OFFSET :off"),
        p).fetchall()
    return total, records_items(rows, q, exact, ctx)


def day_of(instant, zone):
    """The day ``instant`` falls on in ``zone`` (the zone the screen shows times in): ``{date, from, to, zone}``, its
    first and last instant in UTC. The UTC date of the instant is the day before or after near midnight."""
    from datetime import timedelta
    if instant is None:
        return None
    try:
        local = T._aware(instant).astimezone(T.tz(zone)).date()
        a, b = T.day_bounds(local, zone)
    except OverflowError:
        # a time at the edge of the calendar (a report's 0001-01-01 or 9999-12-31 placeholder) has no day in the
        # zone; the hit still shows, without "that day" (Phone reference 1, "medicine", 3 Dec: the whole search failed)
        return None
    return {"date": local.isoformat(), "from": T.iso(a), "to": T.iso(b - timedelta(microseconds=1)), "zone": zone}


def records_items(rows, q, exact, ctx):
    out = []
    for r in rows:
        phone = ctx["phones"].get(str(r.extraction_id), "Phone")
        hit = {"kind": "record", "title": "%s %s" % (phone, r.model_type), "phone_label": phone,
               "extraction_id": str(r.extraction_id), "model_type": r.model_type,
               "time": T.format_row(r.first_instant, ctx["zone"]) if r.first_instant else None,
               "instant": T.iso(r.first_instant), "record_uid": str(r.record_uid), "evidence_file_id": None,
               "deleted": _is_deleted(r.deleted_state), "day": day_of(r.first_instant, ctx["zone"]),
               "open": {"screen": "record", "params": {"record_uid": str(r.record_uid)}}}
        if r.is_sensitive:
            # the value is never sent: the screen offers the logged Reveal for this field (05 section 3.8)
            hit.update(masked=True, field_path=r.field_path, value_index=int(r.value_index or 0),
                       snippet={"before": "%s: " % field_name(r.field_path), "match": MASK,
                                "after": " (hidden; it holds exactly what you typed)"})
        else:
            hit["snippet"] = snippet(r.value, q, exact) or {"before": "", "match": "", "after": r.value[:120]}
        out.append(hit)
    return out


def field_name(field_path):
    """The field a value sits in, from its path (``Entries[2].Word`` is ``Word``)."""
    return re.sub(r"\[\d+\]", "", (field_path or "").rsplit(".", 1)[-1]) or "Value"


def _is_deleted(state):
    return (state or "").lower() in ("deleted", "trash")


# ---- documents ------------------------------------------------------------------------------------------------------------

DOC_FROM = ("FROM evidence_document_texts t JOIN evidence_files f ON f.id = t.evidence_file_id "
            "LEFT JOIN evidence_text_folds x ON x.evidence_file_id = t.evidence_file_id AND x.content_sha256 = "
            "t.content_sha256 AND x.fold_version = :v "
            "WHERE f.case_id = :c AND f.deleted_at IS NULL AND f.source_type IS DISTINCT FROM 'phone_text' "
            "AND t.content IS NOT NULL ")


def _documents(conn, case_id, q, exact, offset, limit):
    """Folded documents match on their folded text; a document whose fold is not ready yet matches as typed
    (case-insensitive), and the count of those is returned so the screen can say so."""
    fq, fq_exact = F.fold_with_map(q)[0], F.fold(q, exact=True)
    if exact:
        cond = "position(:qe in lower(t.content)) > 0"
    else:
        cond = "((x.evidence_file_id IS NOT NULL AND x.content_folded LIKE :like) OR (x.evidence_file_id IS NULL AND " \
               "position(:qe in lower(t.content)) > 0))"
    p = {"c": case_id, "v": document_folds.FOLD_VERSION, "like": _like(fq), "qe": fq_exact}
    if whole_tokens(q, exact):
        p["wlike"] = "% " + p["like"][1:-1] + " %"
        cond = cond.replace("x.content_folded LIKE :like", "(' ' || x.content_folded || ' ') LIKE :wlike")
    counts = conn.execute(text(
        "SELECT count(*) AS n, count(*) FILTER (WHERE x.evidence_file_id IS NULL) AS unfolded " + DOC_FROM +
        "AND " + cond), p).one()
    unprepared = int(conn.execute(text("SELECT count(*) " + DOC_FROM + "AND x.evidence_file_id IS NULL"), p).scalar()
                     or 0)
    total = int(counts.n)
    if not total or not limit:
        return total, [], unprepared
    p.update({"lim": limit, "off": offset})
    rows = conn.execute(text(
        "SELECT f.id, f.original_filename, t.content, t.source_locations, x.content_folded, x.fold_map " + DOC_FROM +
        "AND " + cond + " ORDER BY lower(f.original_filename), f.id LIMIT :lim OFFSET :off"), p).fetchall()
    out = []
    for r in rows:
        snip, page, at = None, None, -1
        if not exact and r.content_folded is not None and fq:
            at = find_folded(r.content_folded, q)
            if at >= 0:
                s, e = F.original_span(r.fold_map, at, at + len(fq))
                snip, page, at = _cut(r.content, s, e), _page(r.source_locations, s), s
        if snip is None:
            snip = snippet(r.content, q, exact) or {"before": "", "match": "", "after": r.content[:120]}
            at = r.content.lower().find(fq_exact) if exact else -1
            page = _page(r.source_locations, at) if at >= 0 else None
        out.append({"kind": "document", "title": r.original_filename, "snippet": snip, "page": page,
                    "record_uid": None, "evidence_file_id": str(r.id),
                    "open": {"screen": "document", "params": {"evidence_file_id": str(r.id), "page": page,
                                                              **_moment(r.source_locations, at)}}})
    return total, out, unprepared


def _production_numbers(conn, case_id, q, offset, limit):
    """Files by production number, with the page when the range has one number per page. Each hit says what kind of
    number it is, and a number only suggested by a file name says so."""
    from sqlalchemy.orm import Session
    from services.production_numbers import find_number
    with Session(bind=conn) as session:
        found = find_number(session, uuid.UUID(str(case_id)), q)
    items = []
    for hit in (found["hits"][offset:offset + limit] if limit else []):
        items.append({"kind": "production_number", "title": hit["file_name"], "label": hit["label"],
                      "snippet": {"before": "", "match": hit["number"], "after": " · " + (hit["note"] or hit["label"])},
                      "page": hit["page"], "record_uid": None, "evidence_file_id": hit["evidence_file_id"],
                      "open": {"screen": "document", "params": {"evidence_file_id": hit["evidence_file_id"],
                                                                "page": hit["page"]}}})
    return found["total"], items


def _moment(locations, at):
    """{start_seconds} of the recording's words a hit is in, or nothing."""
    from services.evidence_text_search_service import _location_for_match
    found = _location_for_match(locations, at) if at >= 0 else None
    return {"start_seconds": found["start_seconds"]} if found and found.get("start_seconds") is not None else {}


def _page(locations, at):
    best = None
    for loc in locations or []:
        s, e = int(loc.get("start_char", 0)), int(loc.get("end_char", 0))
        if s <= at < e and loc.get("page_number") is not None and (best is None or e - s < best[0]):
            best = (e - s, loc.get("page_number"))
    return best[1] if best else None


# ---- machine-generated text (OCR and transcripts) -----------------------------------------------------------------

def _whole(col, whole):
    """The ``:like`` test on ``col``, or for a whole-token query (``whole_tokens``) only ``:wlike`` (see like_sql)."""
    return "%s LIKE :like" % col if not whole else "(' ' || %s || ' ') LIKE :wlike" % col


def _machine_sql(exact, whole=False):
    # a person's correction replaces the machine text in search (07 4.6); the machine text is not searched then
    cond = ("position(:qe in lower(coalesce(d.corrected_text, d.text))) > 0" if exact
            else _whole("coalesce(d.corrected_text_folded, d.text_folded)", whole))
    return ("FROM (SELECT DISTINCT ON (d.file_uid, d.kind) d.* FROM phone_derived_texts d WHERE d.case_id = :c AND "
            "d.state = 'done' " + IN_USE_ORDER + ") d JOIN pv_file f ON f.file_uid = "
            "d.file_uid AND f.case_id = :c WHERE (CAST(:p AS uuid[]) IS NULL OR f.extraction_id = ANY(CAST(:p AS "
            "uuid[]))) AND " + cond)


def _translation_sql(exact, messages=True, whole=False):
    # the latest finished translation of each source, and only one of the text in effect now: a translation of a
    # text corrected since is not searched (05 17.5; only the corrected value is searched)
    # a person's correction of a translation is what is searched; the machine translation stays shown beside it
    exact_cond, like_cond = "lower(coalesce(t.corrected_text, t.text))", "coalesce(t.corrected_text_folded, t.text_folded)"
    cond = "position(:qe in %s) > 0" % exact_cond if exact else _whole(like_cond, whole)
    return ("FROM (SELECT DISTINCT ON (t.source_type, t.source_key) t.* FROM phone_translations t WHERE t.case_id = :c "
            + ("" if messages else "AND t.source_type <> 'message' ") +
            "AND t.state = 'done' ORDER BY t.source_type, t.source_key, t.finished_at DESC, t.id) t "
            "LEFT JOIN pv_comm_event ev ON t.source_type = 'message' AND ev.event_uid = t.source_key AND "
            "ev.case_id = :c LEFT JOIN phone_derived_texts dt ON t.source_type = 'derived_text' AND dt.id = t.source_key "
            "AND dt.case_id = :c "
            # only a translation of the reading in use for its file and kind (a person's latest, else the latest
            # finished; the same reading the PDF prints): a translation of a reading displaced since is not searched
            "AND dt.id IN (SELECT DISTINCT ON (d.file_uid, d.kind) d.id FROM phone_derived_texts d WHERE "
            "d.case_id = :c AND d.state = 'done' " + IN_USE_ORDER + ") "
            "LEFT JOIN pv_file tf ON tf.file_uid = dt.file_uid AND tf.case_id = :c "
            "WHERE t.outcome = 'translated' AND (ev.event_uid IS NOT NULL OR tf.file_uid IS NOT NULL) AND "
            "t.source_sha256 = encode(sha256(convert_to(coalesce(ev.body, dt.corrected_text, dt.text, ''), 'UTF8')), "
            "'hex') AND (CAST(:p AS uuid[]) IS NULL OR coalesce(ev.extraction_id, tf.extraction_id) = ANY(CAST(:p AS "
            "uuid[]))) AND " + cond)


def _machine(conn, case_id, q, exact, phones, offset, limit, ctx, messages=True):
    """Machine texts (OCR, transcripts) and machine translations (05 17.5) in one group, newest first. Each item
    says which it is; a translation cites its original. ``messages`` off leaves out translations of messages: Search
    every phone finds a message by its English among the messages (pd-search, UXP-04)."""
    p = {"c": case_id, "qe": F.fold(q, exact=True), "like": _like(F.fold(q)), "p": phones or None}
    whole = whole_tokens(q, exact)
    if whole:
        p["wlike"] = "% " + p["like"][1:-1] + " %"
    total = int(conn.execute(text("SELECT (SELECT count(*) " + _machine_sql(exact, whole) + ") + (SELECT count(*) "
                                  + _translation_sql(exact, messages, whole) + ")"), p).scalar() or 0)
    if not total or not limit:
        return total, []
    p.update({"lim": limit, "off": offset})
    page = conn.execute(text(
        "SELECT * FROM (SELECT 'derived' AS src, d.id, d.finished_at " + _machine_sql(exact, whole) + " UNION ALL "
        "SELECT 'translation' AS src, t.id, t.finished_at " + _translation_sql(exact, messages, whole) + ") u "
        "ORDER BY u.finished_at DESC, u.src, u.id LIMIT :lim OFFSET :off"), p).fetchall()
    derived = _derived_items(conn, case_id, q, exact, [r.id for r in page if r.src == "derived"], ctx)
    translated = _translation_items(conn, case_id, q, exact, [r.id for r in page if r.src == "translation"], ctx)
    return total, [derived[r.id] if r.src == "derived" else translated[r.id] for r in page]


def _derived_items(conn, case_id, q, exact, ids, ctx):
    from services.phone import derive
    if not ids:
        return {}
    out = {}
    for r in conn.execute(text(
            "SELECT d.id, d.file_uid, d.kind, coalesce(d.corrected_text, d.text) AS text, d.model, d.model_version, "
            "d.finished_at, d.state, d.corrected_at, d.corrected_by_name, d.correction_reason, d.confirmed_at, "
            "d.confirmed_by_name, f.extraction_id, f.local_path FROM phone_derived_texts d JOIN pv_file f ON "
            "f.file_uid = d.file_uid AND f.case_id = :c WHERE d.id = ANY(:i)"), {"c": case_id, "i": ids}):
        phone = ctx["phones"].get(str(r.extraction_id), "Phone")
        name = (r.local_path or "").replace("\\", "/").rsplit("/", 1)[-1] or "File not named in the report"
        out[r.id] = {"kind": "machine_text", "title": "%s %s: %s" % (
                         phone, "text read from" if r.kind == "ocr" else "transcript of", name),
                     "phone_label": phone, "machine_generated": r.corrected_at is None,
                     "origin": derive.origin(dict(r._mapping)),
                     "label": derive.label(r.model, r.model_version, r.finished_at),
                     "snippet": snippet(r.text, q, exact) or {"before": "", "match": "", "after": (r.text or "")[:120]},
                     "record_uid": None, "evidence_file_id": None, "file_uid": str(r.file_uid),
                     "extraction_id": str(r.extraction_id),
                     "open": {"screen": "media", "params": {"file_uid": str(r.file_uid),
                                                            "extraction_id": str(r.extraction_id)}}}
    return out


ORIGINAL_CHARS = 200


def _translation_items(conn, case_id, q, exact, ids, ctx):
    from services.phone import translate
    if not ids:
        return {}
    out = {}
    for r in conn.execute(text(
            "SELECT t.id, t.source_type, t.source_key, coalesce(t.corrected_text, t.text) AS text, t.model, "
            "t.model_version, t.detected_language_name, t.corrected_at, t.corrected_by_name, t.confirmed_at, "
            "ev.body, ev.record_uid, ev.thread_key, ev.extraction_id AS ev_ext, ev.app, dt.kind AS dkind, "
            "coalesce(dt.corrected_text, dt.text) AS dtext, dt.file_uid, tf.extraction_id AS f_ext, tf.local_path "
            "FROM phone_translations t LEFT JOIN pv_comm_event ev ON t.source_type = 'message' AND ev.event_uid = "
            "t.source_key AND ev.case_id = :c LEFT JOIN phone_derived_texts dt ON t.source_type = 'derived_text' AND "
            "dt.id = t.source_key LEFT JOIN pv_file tf ON tf.file_uid = dt.file_uid AND tf.case_id = :c "
            "WHERE t.id = ANY(:i)"), {"c": case_id, "i": ids}):
        ext = str(r.ev_ext or r.f_ext)
        phone = ctx["phones"].get(ext, "Phone")
        original = r.body if r.source_type == "message" else r.dtext
        if r.source_type == "message":
            what = "message"
            where = {"screen": "conversations", "params": {"phone": ext, "thread": r.thread_key,
                                                           "event": str(r.source_key), "q": q, "exact": exact}}
        else:
            name = (r.local_path or "").replace("\\", "/").rsplit("/", 1)[-1] or "File not named in the report"
            what = "%s %s" % ("transcript of" if r.dkind == "transcript" else "text read from", name)
            where = {"screen": "media", "params": {"file_uid": str(r.file_uid), "extraction_id": ext}}
        out[r.id] = {"kind": "machine_translation", "title": "%s machine translation of a %s" % (phone, what)
                     if r.source_type == "message" else "%s machine translation of the %s" % (phone, what),
                     "phone_label": phone, "machine_generated": r.corrected_at is None,
                     "label": translate.label(r.model, r.model_version),
                     "origin": translate.origin(dict(r._mapping)),
                     "translated_from": r.detected_language_name,
                     "original": {"text": (original or "")[:ORIGINAL_CHARS],
                                  "clipped": len(original or "") > ORIGINAL_CHARS, "chars": len(original or "")},
                     "snippet": snippet(r.text, q, exact) or {"before": "", "match": "", "after": (r.text or "")[:120]},
                     "record_uid": str(r.record_uid) if r.record_uid else None, "evidence_file_id": None,
                     "extraction_id": ext, "translation_id": str(r.id), "open": where}
        if r.file_uid:
            out[r.id]["file_uid"] = str(r.file_uid)
    return out


# ---- entry points -----------------------------------------------------------------------------------------------------------

def _context(conn, case_id):
    from services.phone import readings
    return {"phones": readings.phone_labels(conn, case_id), "zone": streams.case_zone(conn, case_id)["name"],
            "labels": L.LabelContext(conn, case_id, "phone")}


def _group(conn, case_id, group, q, exact, phones, start, end, offset, limit, ctx, short):
    licence_search.require()
    unprepared = None
    if group in COMM_KINDS:
        total, items = (0, []) if short else _comm(conn, case_id, group, q, exact, phones, start, end, offset, limit,
                                                   ctx)
    elif group == "people":
        total, items = _people(conn, case_id, q, exact, short, offset, limit)
    elif group == "records":
        total, items = (0, []) if short else _records(conn, case_id, q, exact, phones, offset, limit, ctx, start, end)
    elif group == "machine_text":
        total, items = (0, []) if short else _machine(conn, case_id, q, exact, phones, offset, limit, ctx)
    elif group == "documents":
        total, items, unprepared = (0, [], None) if short else _documents(conn, case_id, q, exact, offset, limit)
    elif group == "production_numbers":
        total, items = _production_numbers(conn, case_id, q, offset, limit)
    elif group == "payments":
        from services.search.payments import NOT_SEARCHED as PAYMENTS_NOT_SEARCHED, search_payments
        # a short code (whole_tokens) is not searched among payments: as a substring of amounts and descriptions it
        # read every payment (43 s on the demo case) and matched none
        total, items, totals = (0, [], None) if short or whole_tokens(q, exact) else search_payments(conn, case_id, q, offset=offset,
                                                                              limit=limit)
        out = {"group": group, "total": total, "items": items, "totals": totals, "searched": PAYMENTS_NOT_SEARCHED,
               "next_cursor": str(offset + len(items)) if offset + len(items) < total else None}
        return out
    else:
        raise SearchError("No search group called %s." % group)
    out = {"group": group, "total": total, "items": items,
           "next_cursor": str(offset + len(items)) if offset + len(items) < total else None}
    if unprepared:
        out["note"] = ("%s %s still being prepared for this search; %s matched as typed, without folding."
                       % ("{:,}".format(unprepared), "document is" if unprepared == 1 else "documents are",
                          "it is" if unprepared == 1 else "they are"))
    return out


def search(conn, case_id, q, *, exact=False, groups=GROUPS, phones=None, start=None, end=None) -> dict:
    q = (q or "").strip()
    if not q:
        raise SearchError("Type something to search for.")
    short = is_short(q, exact)
    ctx = _context(conn, case_id)
    out = [_group(conn, case_id, g, q, exact, phones, start, end, 0, FIRST, ctx, short) for g in groups]
    for g in out:  # the Enter rule's order (11.4): exact name first, then the group whose top hit is newest text
        g["score"] = _score(g, q, exact)
    limits = coverage_limits(conn, case_id, phones)
    return {"query": q, "folded_query": F.fold(q, exact=exact), "exact": exact, "complete": not limits,
            "limits": limits, "short": SHORT if short else None, "groups": out,
            "not_searched": NOT_SEARCHED + unread_files(conn, case_id)}


def coverage_limits(conn, case_id, phones=None) -> list:
    """The phones in scope still being read or only partly read: the same words Conversations shows (3.8, 4.2), so a
    search total is never presented as whole while a phone it counts from is incomplete."""
    from services.phone.filters import StreamFilter
    return streams.limits_for(conn, StreamFilter(case_id=str(case_id), phones=[str(p) for p in phones or []]))


def unread_files(conn, case_id) -> list:
    """Evidence files of the case with no text read (still waiting, failed, or not documents): not searched, said
    with their count. Internal copies and phone thread documents are not evidence listings and are left out."""
    from sqlalchemy import func, select

    from postgres.models.evidence import EvidenceDocumentText, EvidenceFile
    from services.financial.source_lineage import visible_evidence_condition
    n = conn.execute(select(func.count()).select_from(EvidenceFile).outerjoin(
        EvidenceDocumentText, EvidenceDocumentText.evidence_file_id == EvidenceFile.id).where(
        EvidenceFile.case_id == case_id, visible_evidence_condition(),
        EvidenceDocumentText.content.is_(None))).scalar() or 0
    if not n:
        return []
    return [{"group": "unread_files", "reason": "%s %s no text read yet (still waiting, failed, or not a document) "
             "and %s not searched." % ("{:,}".format(n), "file has" if n == 1 else "files have",
                                       "is" if n == 1 else "are")}]


def group_page(conn, case_id, q, group, *, cursor=None, limit=MAX_PAGE, exact=False, phones=None, start=None,
               end=None) -> dict:
    q = (q or "").strip()
    if not q:
        raise SearchError("Type something to search for.")
    if not 1 <= limit <= MAX_PAGE:
        raise SearchError("A page holds 1 to 200 hits.")
    offset = int(cursor or 0)
    short = is_short(q, exact)
    limits = coverage_limits(conn, case_id, phones)
    return dict(_group(conn, case_id, group, q, exact, phones, start, end, offset, limit, _context(conn, case_id),
                       short), query=q, complete=not limits, limits=limits)


def _score(g, q, exact):
    if not g["items"]:
        return 0.0
    top = g["items"][0]
    fq = F.fold(q, exact=exact)
    if g["group"] == "people" and F.fold(top["title"], exact=exact) == fq:
        return 3.0
    base = {"messages": 2.0, "people": 1.5, "emails": 1.4, "calls": 1.2, "documents": 1.1, "records": 1.0, "machine_text": 0.9,
            "payments": 1.05}
    return base.get(g["group"], 1.0)


def freeze_group(db, user, case_id, q, group, *, exact=False, phones=None) -> dict:
    """A whole search group as one ``phone_selection`` (07 J-5, section 6.1): the message, call and email groups by the
    stream filter they count with, so every copy is held; the other phone groups by the records their hits name. The
    group's total and any hit with no phone record behind it come back as ``group_total`` and ``left_out``."""
    licence_search.require()
    from services.phone import selections
    from services.phone.filters import StreamFilter
    conn = db.connection()
    if group in COMM_KINDS:
        f = _comm_filter(case_id, group, q, exact, phones or [], None, None)
        total = group_page(conn, case_id, q, group, limit=1, exact=exact, phones=phones)["total"]
        out = selections.freeze(db, f, user, 'Every %s matching "%s"' % (group[:-1], q))
        return dict(out, group_total=int(total), left_out=max(0, int(total) - int(out["event_count"])))
    uids, cursor, total = [], None, 0
    while True:
        page = group_page(conn, case_id, q, group, cursor=cursor, limit=MAX_PAGE, exact=exact, phones=phones)
        total = int(page["total"])
        uids += [i["record_uid"] for i in page["items"] if i.get("record_uid")]
        cursor = page["next_cursor"]
        if not cursor:
            break
    f = StreamFilter.model_validate({"case_id": str(case_id), "text": {"query": q, "exact_characters": exact},
                                     **({"phones": phones} if phones else {})})
    out = selections.freeze_records(db, f, uids, user, 'Every hit in %s matching "%s"' % (group.replace("_", " "), q))
    return dict(out, group_total=total, left_out=total - int(out["record_count"]))
