"""The texts a phone holds that can carry a mention: messages and e-mails, and its notes and calendar entries.

Each text comes with who wrote it (the speaker, whose "I" it is) and who it was written to, as person keys from the
Corroborate store, so "I'll drive up Friday" is about the sender and "before you head up" about the recipient. Texts
are read in order of (time, record id), so a run can stop and carry on from the last one it finished.

An HTML e-mail is read as its plain text (``plain``): its markup is not words a person wrote. On Phone reference 1 the
word rules read 1,122 mentions in 600 texts, most from the markup and footers of HTML adverts ("Frankfort Drive" in a
style sheet read as travel, "Sent by" as handed over). The body kept with a mention is the same plain text, so its
words and their place match what the screen shows.
"""
from __future__ import annotations

import html
import re
from collections import defaultdict

from sqlalchemy import text

from services.corroborate import model as M

PAGE = 200
NOTE_TYPES = ("Note", "CalendarEntry")

_HIDDEN = re.compile(r"<(style|script|head|title)\b.*?</\1\s*>|<!--.*?-->", re.S | re.I)
_BREAK = re.compile(r"<\s*/?\s*(?:br|p|div|tr|li|ul|ol|table|h[1-6]|blockquote|section|article|header|footer|hr)\b[^>]{0,2000}>",
                    re.I)
_TAG = re.compile(r"<[^<>]*>")  # any length: an embedded image or a long style attribute is one tag


_BULK = re.compile(r"\bunsubscribe\b|\bopt[- ]out\b|\bmanage (?:your )?(?:e-?mail )?(?:preferences|subscriptions)\b|"
                   r"\bview (?:it |this (?:e-?mail |message )?)?(?:in (?:your |a )?browser|online|as (?:a )?web ?page)\b|"
                   r"\bweb version\b|\b(?:prefer not to|no longer wish to|no longer want to) receiv\w*\b|"
                   r"\bcommercial e-?mails?\b",
                   re.I)


def is_bulk(text: dict) -> bool:
    """An e-mail sent to a list (an advert, a newsletter): it carries an unsubscribe, opt-out, preferences, web-version
    or view-online line, or says how to stop receiving commercial e-mail. Nobody in the case wrote it, so the word rules
    read no mention in it. On Phone reference 1, 122 such e-mails in 600 texts gave 825 of the rules' 963 mentions;
    bank alerts and personal mail have no such line."""
    return text.get("kind") == "email" and bool(_BULK.search(text.get("body") or ""))


def plain(body: str) -> str:
    """``body`` as the words a reader sees: an HTML e-mail without its markup, style sheet and head, one line per
    block; any other text unchanged."""
    if not body or len(_TAG.findall(body, 0, 200000)) < 3:
        return body
    v = _TAG.sub(" ", _BREAK.sub("\n", _HIDDEN.sub("\n", body)))
    v = html.unescape(v).replace("\xa0", " ").replace("\u200c", "").replace("\u200b", "")
    return "\n".join(line for line in (" ".join(l.split()) for l in v.splitlines()) if line)


def texts(db, case_id, extraction_id, people, after=None, limit=PAGE) -> list[dict]:
    """Up to ``limit`` texts of the phone after the cursor ``after`` = (instant, record uid)."""
    owner = next((p["key"] for p in people if str(extraction_id) in p["phones"]), None)
    params = {"c": str(case_id), "e": str(extraction_id), "lim": limit}
    cond = ""
    if after:
        cond = " AND (c.sort_instant, c.record_uid::text) > (CAST(:at AS timestamptz), :uid)"
        params.update(at=after[0], uid=str(after[1]))
    rows = db.execute(text(
        "SELECT c.record_uid, c.kind, c.sort_instant, c.body, c.direction, c.app, c.thread_key FROM phone_comm_events c "
        "WHERE c.case_id = :c AND c.extraction_id = :e AND c.kind IN ('message', 'email') AND c.sort_instant IS NOT NULL "
        "AND COALESCE(c.body, '') <> ''" + cond + " ORDER BY c.sort_instant, c.record_uid::text LIMIT :lim"), params).fetchall()
    parts = defaultdict(list)
    if rows:
        for uid, raw, role, own in db.execute(text(
                "SELECT record_uid, identifier_raw, role, COALESCE(is_phone_owner, false) FROM phone_participations WHERE "
                "case_id = :c AND record_uid = ANY(CAST(:u AS uuid[]))"),
                {"c": str(case_id), "u": [str(r[0]) for r in rows]}):
            parts[str(uid)].append((raw, role, own))
    out = []
    for uid, kind, at, body, direction, app, thread in rows:
        others = [(raw, role) for raw, role, own in parts.get(str(uid), []) if not own and raw]
        keys = [k for k in (M.person_for_value(people, raw) for raw, _ in others) if k and k != owner]
        if direction == "outgoing":
            speaker, addressee = owner, list(dict.fromkeys(keys))
        else:
            sender = next((M.person_for_value(people, raw) for raw, role in others if role in ("sender", "from")), None)
            speaker = sender or (keys[0] if len(keys) == 1 else None)
            addressee = [owner] if owner else []
        out.append({"record_uid": str(uid), "kind": kind, "at": M.as_utc(at), "body": plain(body), "direction": direction,
                    "app": app, "thread": thread, "speaker": speaker, "addressee": addressee,
                    "counterpart_values": [raw for raw, _ in others][:5]})
    return out


def notes(db, case_id, extraction_id, people, limit=2000):
    """The phone's notes and calendar entries, read in one pass after its messages."""
    owner = next((p["key"] for p in people if str(extraction_id) in p["phones"]), None)
    rows = db.execute(text(
        "SELECT r.record_uid, r.model_type, r.first_instant, string_agg(t.value, ' · ' ORDER BY t.field_path) FROM pv_record r "
        "JOIN pv_text t ON t.record_uid = r.record_uid AND t.field_path IN ('Title', 'Body', 'Summary', 'Details', 'Subject', "
        "'Location') WHERE r.case_id = :c AND r.extraction_id = :e AND r.model_type = ANY(:t) AND r.first_instant IS NOT NULL "
        "GROUP BY 1, 2, 3 ORDER BY 3 LIMIT :lim"), {"c": str(case_id), "e": str(extraction_id), "t": list(NOTE_TYPES),
                                                    "lim": limit}).fetchall()
    return [{"record_uid": str(uid), "kind": "note" if mt == "Note" else "calendar", "at": M.as_utc(at), "body": body or "",
             "direction": None, "app": None, "thread": None, "speaker": owner, "addressee": [], "counterpart_values": []} for uid, mt, at, body in rows if body]


def parts(db, case_id, extraction_id) -> dict:
    """What a reading of the phone reads, one count per kind, and the messages it cannot read: ``messages`` and
    ``emails`` with words and a time, ``notes`` and ``calendar`` entries with words and a time (read after the
    messages, as ``notes`` reads them), ``texts`` their sum (what ``texts_read`` reaches), and ``messages_unread``: the
    phone's messages without words or a time. ``messages`` + ``messages_unread`` is the phone's message count on its
    facts page (Phones-only check C7: 1,093 messages; a reading reads 1,090 messages, 3 e-mails and 1 calendar entry,
    1,094 texts, and 3 messages have no time)."""
    c, e = str(case_id), str(extraction_id)
    row = db.execute(text(
        "SELECT count(*) FILTER (WHERE kind = 'message' AND sort_instant IS NOT NULL AND COALESCE(body, '') <> ''), "
        "count(*) FILTER (WHERE kind = 'email' AND sort_instant IS NOT NULL AND COALESCE(body, '') <> ''), "
        "count(*) FILTER (WHERE kind = 'message' AND (sort_instant IS NULL OR COALESCE(body, '') = '')) "
        "FROM phone_comm_events WHERE case_id = :c AND extraction_id = :e AND kind IN ('message', 'email')"),
        {"c": c, "e": e}).one()
    by = dict(db.execute(text(  # the same records, order and limit as notes()
        "SELECT model_type, count(*) FROM (SELECT r.model_type FROM pv_record r WHERE r.case_id = :c AND "
        "r.extraction_id = :e AND r.model_type = ANY(:t) AND r.first_instant IS NOT NULL AND EXISTS (SELECT 1 FROM pv_text t "
        "WHERE t.record_uid = r.record_uid AND t.field_path IN ('Title', 'Body', 'Summary', 'Details', 'Subject', 'Location')) "
        "ORDER BY r.first_instant LIMIT 2000) x GROUP BY 1"), {"c": c, "e": e, "t": list(NOTE_TYPES)}).fetchall())
    notes_n, cal = int(by.get("Note", 0)), int(by.get("CalendarEntry", 0))
    out = {"messages": int(row[0] or 0), "emails": int(row[1] or 0), "notes": notes_n, "calendar": cal,
           "messages_unread": int(row[2] or 0)}
    out["texts"] = out["messages"] + out["emails"] + out["notes"] + out["calendar"]
    return out


def count(db, case_id, extraction_id) -> int:
    """The texts a reading reads: messages and e-mails with words and a time, then notes and calendar entries."""
    return parts(db, case_id, extraction_id)["texts"]
