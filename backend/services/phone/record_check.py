"""Check a record yourself (pd-trust B): a person pastes what Cellebrite Reader shows for one record and Loupe finds it
on this phone, or says why it is not here.

What a person can paste:
- the record's id (the 36-character id the report gives each record, ``source_model_id``);
- an entry number: Reader numbers the entries of each category from 1, in the report's order, so entry N of a
  category is the Nth record of that type here (``document_index``, ``ordinal``); with no category chosen, entry N of
  every category that has one;
- words: the phone's own search (services.search.phone_search) on this phone alone.

When nothing is found it says why: a partly read phone may hold it after the point where reading stopped; otherwise
it is not in the report as Loupe read it. Sensitive values (passwords, cookies) come back masked.
"""
from __future__ import annotations

import re

from sqlalchemy import text

from services.phone import body as B
from services.phone import cellebrite_check as C
from services.phone import ids, sensitive, streams
from services.phone import time_display as T

GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
NUMBER = re.compile(r"^(?:#|entry|record|no\.?)?\s*(\d[\d,. ]*)$", re.IGNORECASE)
MAX_FIELDS = 6
MAX_FOUND = 10
EMPTY = "Paste a message's words, a record's id or an entry number from Cellebrite Reader."


class NotFound(Exception):
    pass


def _reader_name(model_type) -> str:
    return C.READER.get(model_type, (C._words(model_type),))[0]


def _phone(conn, case_id, ext):
    row = conn.execute(text(
        "SELECT capture_state::text AS state, flags FROM phone_extractions WHERE id = CAST(:e AS uuid) AND case_id = "
        "CAST(:c AS uuid)"), {"e": str(ext), "c": str(case_id)}).mappings().first()
    if row is None:
        raise NotFound(str(ext))
    return row


def _entry_of(conn, ext, doc, ordinal, model_type) -> int:
    return int(conn.execute(text(
        "SELECT count(*) FROM phone_records WHERE extraction_id = CAST(:e AS uuid) AND model_type = :t AND "
        "(document_index, ordinal) <= (:d, :o)"), {"e": str(ext), "t": model_type, "d": doc, "o": ordinal}).scalar())


def _describe(conn, case_id, ext, row, zone, entry=None) -> dict:
    """One record as the screen shows it: category and entry, title, time, deleted, its first fields (masked where
    sensitive) and the link that opens it."""
    uid = str(ids.record_uid(str(ext), row.document_index, row.ordinal))
    s = conn.execute(text(
        "SELECT title, first_instant FROM phone_record_summaries WHERE record_uid = CAST(:u AS uuid) ORDER BY "
        "generation DESC LIMIT 1"), {"u": uid}).first()
    fields = []
    for fv in B.fields(row.body):
        vals = [v.text for v in fv.real_values if v.text and v.text.strip()]
        # a time is shown once, in the case zone (``when``), never as the report writes it (UXP-27)
        if not fv.name or not vals or "TimeStamp" in fv.value_types:
            continue
        shown = sensitive.masked(row.model_type, fv.name, vals[0]) if sensitive.is_sensitive(row.model_type, fv.name) \
            else vals[0]
        fields.append({"name": fv.name, "text": shown[:300]})
        if len(fields) >= MAX_FIELDS:
            break
    if entry is None:
        entry = _entry_of(conn, ext, row.document_index, row.ordinal, row.model_type)
    return {"record_uid": uid, "model_type": row.model_type, "category": _reader_name(row.model_type),
            "entry": entry, "cellebrite_id": row.source_model_id, "title": s.title if s else None,
            "when": T.format_full(s.first_instant, zone) if s and s.first_instant else None,
            "deleted": (row.deleted_state or "").lower() == "deleted", "partial": bool(row.is_partial),
            "fields": fields, "link": "/cases/%s/records/%s" % (case_id, uid)}


def _stop_words(phone) -> str | None:
    """Why a record may be missing on a partly read phone."""
    if phone["state"] != "captured_incomplete":
        return None
    line = ((phone["flags"] or {}).get("incomplete_source") or {}).get("line")
    return ("This phone was read only part way%s. A record after that point is not in Loupe until the report is read "
            "again." % ((" (reading stopped at line %s of the report)" % format(line, ",")) if line else ""))


def _by_id(conn, case_id, ext, q, zone, phone) -> dict:
    rows = conn.execute(text(
        "SELECT document_index, ordinal, model_type, source_model_id, deleted_state, is_partial, body FROM "
        "phone_records WHERE extraction_id = CAST(:e AS uuid) AND source_model_id = :i ORDER BY document_index, "
        "ordinal LIMIT 3"), {"e": str(ext), "i": q.lower()}).fetchall()
    if not rows:
        rows = conn.execute(text(
            "SELECT document_index, ordinal, model_type, source_model_id, deleted_state, is_partial, body FROM "
            "phone_records WHERE extraction_id = CAST(:e AS uuid) AND lower(source_model_id) = :i ORDER BY "
            "document_index, ordinal LIMIT 3"), {"e": str(ext), "i": q.lower()}).fetchall()
    found = [_describe(conn, case_id, ext, r, zone) for r in rows]
    why = None
    if not found:
        why = _stop_words(phone) or ("No record of this phone has that id. Check that it comes from this phone's "
                                     "report: each report gives its records their own ids.")
        why = "Record %s is not in Loupe. %s" % (q, why)
    return {"how": "id", "headline": "Found: record %s" % q if found else None, "found": found, "why": why}


def _by_number(conn, case_id, ext, n, zone, phone, model_type=None) -> dict:
    counts = {r.typ: int(r.num) for r in conn.execute(text(C._KEPT), {"e": str(ext)})}
    if model_type:
        counts = {model_type: counts.get(model_type, 0)}
    have = [t for t, c in counts.items() if c >= n]
    order = {t: i for i, t in enumerate(C.READER)}
    have.sort(key=lambda t: (order.get(t, len(order)), _reader_name(t).lower()))
    found = []
    for t in have[:MAX_FOUND]:
        r = conn.execute(text(
            "SELECT document_index, ordinal, model_type, source_model_id, deleted_state, is_partial, body FROM "
            "phone_records WHERE extraction_id = CAST(:e AS uuid) AND model_type = :t ORDER BY document_index, ordinal "
            "OFFSET :o LIMIT 1"), {"e": str(ext), "t": t, "o": n - 1}).first()
        if r is not None:
            found.append(_describe(conn, case_id, ext, r, zone, entry=n))
    num = format(n, ",")
    why = None
    if not found:
        if model_type:
            have_n = counts.get(model_type, 0)
            why = "Entry %s of %s is not in Loupe: Loupe holds %s %s entries." % (
                num, _reader_name(model_type), format(have_n, ","), _reader_name(model_type))
        else:
            why = "Entry %s is not in Loupe: no category of this phone has that many entries." % num
        stop = _stop_words(phone)
        why = "%s %s" % (why, stop) if stop else "%s Check the entry number in Reader." % why
    head = None
    if found:
        head = ("Entry %s of %s" % (num, found[0]["category"]) if len(found) == 1 else
                "Entry %s in %s categories. Choose the category to see one." % (num, len(have)))
    return {"how": "number", "headline": head, "found": found, "why": why,
            "more": max(0, len(have) - MAX_FOUND)}


def _by_words(conn, case_id, ext, q, phone) -> dict:
    from services.search import phone_search as P
    try:
        res = P.phone_search(conn, case_id, q, phones=[str(ext)], people=False)
    except P.PhoneSearchError as exc:
        return {"how": "words", "headline": None, "found": [], "hits": [], "why": str(exc)}
    hits = [i for g in res["groups"] for i in g["items"]][:MAX_FOUND]
    total = int(res["total"])
    why = None
    if not total:
        if res.get("short"):
            why = res["short"]
        else:
            stop = _stop_words(phone)
            why = ("Not in Loupe: no record of this phone holds these words. %s" % (
                stop or "Check the words against Reader: Loupe matches whole words, ignoring accents and capitals."))
    head = None
    if total:
        head = "Found %s %s with these words" % (format(total, ","), "record" if total == 1 else "records")
    return {"how": "words", "headline": head, "found": [], "hits": hits, "total": total, "why": why}


def check(conn, case_id, extraction_id, q, model_type=None) -> dict:
    """Find what a person pasted from Reader on this phone, or say why it is not here."""
    phone = _phone(conn, case_id, extraction_id)
    q = (q or "").strip()
    out = {"case_id": str(case_id), "extraction_id": str(extraction_id), "query": q}
    if not q:
        out.update({"how": None, "headline": None, "found": [], "why": EMPTY})
        return out
    zone = streams.case_zone(conn, case_id)["name"]
    m = NUMBER.match(q)
    if GUID.match(q):
        out.update(_by_id(conn, case_id, extraction_id, q, zone, phone))
    elif m and int(re.sub(r"\D", "", m.group(1)) or 0) > 0:
        out.update(_by_number(conn, case_id, extraction_id, int(re.sub(r"\D", "", m.group(1))), zone, phone,
                              model_type))
    else:
        out.update(_by_words(conn, case_id, extraction_id, q, phone))
    out.setdefault("hits", [])
    return out
