"""English beside a case's conversations, by choice, and correcting a conversation's English in bulk (lx-transview).

Showing translations is a choice: one setting for the case and a switch per conversation, off unless a person turns
it on. Translating goes on in the background either way (lx-mediaauto), so Spanish text stays searchable in English.

Bulk work is the per-translation path run many times: ``translate.correct`` for each find-and-replace hit and
``translate.confirm`` for each translation of a stretch marked reviewed. Each keeps the machine translation as it was
made; the corrected text is the one searched and exported; each save is one decision in the case ledger.
"""
from __future__ import annotations

import re

from sqlalchemy import text

from services.phone import translate

CASE = ""  # the thread_key of the case-wide row
MAX_FIND = 200
REPLACE_REASON = 'Replaced "%s" with "%s" across the conversation\'s English'
EDIT_REASON = "Corrected in the English panel with the original beside it"


class ViewError(ValueError):
    status = 422


NOBODY = "00000000-0000-0000-0000-000000000000"


def _row(conn, case_id, thread_key, user_id=None):
    return conn.execute(text(
        "SELECT v.shown, v.mode, v.updated_at, u.name FROM phone_translation_views v LEFT JOIN users u ON u.id = v.updated_by "
        "WHERE v.case_id = CAST(:c AS uuid) AND v.thread_key = :k AND coalesce(v.user_id, CAST(:n AS uuid)) = "
        "CAST(:u AS uuid)"), {"c": str(case_id), "k": thread_key, "n": NOBODY,
                              "u": str(user_id) if user_id else NOBODY}).first()


def case_setting(conn, case_id) -> dict:
    """The case's default: "beside", "only" or "off", and who set it. No row: off."""
    r = _row(conn, case_id, CASE)
    return {"shown": bool(r.shown) if r else False, "mode": _mode(r.shown, r.mode) if r else "off",
            "set_by": (r.name or "a person") if r else None, "set_at": r.updated_at.isoformat() if r else None}


def own_setting(conn, case_id, user_id) -> dict | None:
    """One person's own choice for every conversation of the case (cf-trans C), or None when they follow the case."""
    r = _row(conn, case_id, CASE, user_id) if user_id else None
    if r is None:
        return None
    return {"shown": bool(r.shown), "mode": _mode(r.shown, r.mode), "set_at": r.updated_at.isoformat()}


def view(conn, case_id, thread_key, user_id) -> dict:
    """Whether one conversation shows its English to this person, and how: their own choice for that conversation,
    else their own choice for every conversation of the case, else the case's default. Nobody's choice changes what
    anyone else sees; only the case's default is shared."""
    case = case_setting(conn, case_id)
    mine = own_setting(conn, case_id, user_id)
    own = _row(conn, case_id, thread_key, user_id) if thread_key else None
    if own is not None:
        return {"shown": bool(own.shown), "mode": _mode(own.shown, own.mode), "basis": "conversation", "case": case,
                "mine": mine, "set_by": own.name or "a person", "set_at": own.updated_at.isoformat()}
    if mine is not None:
        return {"shown": mine["shown"], "mode": mine["mode"], "basis": "mine", "case": case, "mine": mine,
                "set_by": None, "set_at": mine["set_at"]}
    return {"shown": case["shown"], "mode": case["mode"], "basis": "case", "case": case, "mine": None,
            "set_by": case["set_by"], "set_at": case["set_at"]}


MODES = ("beside", "off", "only")


def _mode(shown, mode) -> str:
    """"off", "beside" (the English beside the original) or "only" (the English in place of the original, which is
    kept as it is)."""
    return "off" if not shown else ("only" if mode == "only" else "beside")


def _check(mode):
    if mode not in MODES:
        raise ViewError("Choose English beside, off or only.")


def set_case(conn, case_id, shown, user_id, mode: str | None = None) -> None:
    """The case's default, for everyone on the case who has not made their own choice. ``mode`` sets ``shown``."""
    if mode is not None:
        _check(mode)
        shown = mode != "off"
    _upsert(conn, case_id, CASE, None, shown, user_id, mode="only" if mode == "only" else None)


def set_mine(conn, case_id, mode: str | None, user_id) -> int:
    """One person's own choice for every conversation of the case; None goes back to the case's default. Their own
    choices for single conversations are cleared, so "every conversation" holds; returns how many were cleared.
    Nobody else's choice is touched."""
    if not user_id:
        raise ViewError("Sign in to choose.")
    cleared = conn.execute(text(
        "DELETE FROM phone_translation_views WHERE case_id = CAST(:c AS uuid) AND thread_key <> '' "
        "AND user_id = CAST(:u AS uuid)"), {"c": str(case_id), "u": str(user_id)}).rowcount or 0
    if mode is None:
        conn.execute(text("DELETE FROM phone_translation_views WHERE case_id = CAST(:c AS uuid) AND thread_key = '' "
                          "AND user_id = CAST(:u AS uuid)"), {"c": str(case_id), "u": str(user_id)})
        return cleared
    _check(mode)
    _upsert(conn, case_id, CASE, user_id, mode != "off", user_id, mode="only" if mode == "only" else None)
    return cleared


def set_own(conn, case_id, thread_key: str, shown, user_id, mode: str | None = None) -> None:
    """One person's own switch for one conversation; ``shown`` None goes back to the case setting. ``mode``:
    "beside", "off" or "only" (sets ``shown`` too)."""
    if not thread_key:
        raise ViewError("Name the conversation.")
    if mode is not None:
        _check(mode)
        shown = mode != "off"
    if shown is None:
        conn.execute(text("DELETE FROM phone_translation_views WHERE case_id = CAST(:c AS uuid) AND thread_key = :k "
                          "AND user_id = CAST(:u AS uuid)"), {"c": str(case_id), "k": thread_key, "u": str(user_id)})
        return
    _upsert(conn, case_id, thread_key, user_id, shown, user_id, mode="only" if mode == "only" else None)


def _upsert(conn, case_id, thread_key, owner, shown, user_id, mode=None):
    conn.execute(text(
        "INSERT INTO phone_translation_views (case_id, user_id, thread_key, shown, mode, updated_by, updated_at) VALUES "
        "(CAST(:c AS uuid), CAST(:o AS uuid), :k, :s, :m, CAST(:u AS uuid), now()) ON CONFLICT (case_id, thread_key, "
        "(coalesce(user_id, '00000000-0000-0000-0000-000000000000'::uuid))) DO UPDATE SET shown = EXCLUDED.shown, "
        "mode = EXCLUDED.mode, updated_by = EXCLUDED.updated_by, updated_at = now()"),
        {"c": str(case_id), "o": str(owner) if owner else None, "k": thread_key, "s": bool(shown), "m": mode,
         "u": str(user_id) if user_id else None})


def thread_translations(conn, case_id, thread_key) -> list:
    """Each message of a conversation with text, in reading order, with the translation shown for it (or None)."""
    evs = conn.execute(text(
        "SELECT event_uid, body FROM pv_comm_event WHERE case_id = CAST(:c AS uuid) AND thread_key = :k "
        "ORDER BY sort_instant NULLS LAST, event_uid"), {"c": str(case_id), "k": thread_key}).fetchall()
    if not evs:
        raise LookupError("This conversation is not in this case.")
    got = translate.latest_for(conn, case_id, "message", [e.event_uid for e in evs if (e.body or "").strip()])
    return [{"event_uid": str(e.event_uid), "translation": got.get(str(e.event_uid))}
            for e in evs if (e.body or "").strip()]


def _editable(t) -> bool:
    return bool(t and t["state"] == "done" and t["outcome"] == "translated" and not t["stale"])


def _pattern(find: str, match_case: bool, whole_words: bool = True):
    """Whole words: an end of ``find`` that is a letter or digit must not touch another one in the text, so finding
    "aces" leaves "places" alone. An end that is punctuation or a space matches as typed."""
    body = re.escape(find)
    if whole_words:
        if re.match(r"\w", find):
            body = r"(?<!\w)" + body
        if re.search(r"\w$", find):
            body += r"(?!\w)"
    return re.compile(body, 0 if match_case else re.IGNORECASE)


def replace(db, *, case_id, thread_key, find: str, replacement: str, match_case: bool, user, apply: bool,
            reason: str = "", whole_words: bool = True) -> dict:
    """Find and replace across one conversation's English. Without ``apply``: every change it would make, before and
    after, so a person sees them first. With ``apply``: each change saved as a correction (the machine translation
    kept). Translations of an earlier text of a corrected message are left out and counted. Whole words (the
    default) never changes part of a longer word."""
    find = find or ""
    if not find.strip():
        raise ViewError("Type the words to find.")
    if len(find) > MAX_FIND:
        raise ViewError("The words to find are longer than %d characters." % MAX_FIND)
    pat = _pattern(find, match_case, whole_words)
    items, out_of_date = [], 0
    for m in thread_translations(db.connection(), case_id, thread_key):
        t = m["translation"]
        if not (t and t["state"] == "done" and t["outcome"] == "translated"):
            continue
        current = t["effective_text"] or ""
        if not pat.search(current):
            continue
        if t["stale"]:
            out_of_date += 1
            continue
        after = pat.sub(lambda _m: replacement, current)
        if after.strip() and after != current:
            items.append({"translation_id": t["id"], "event_uid": m["event_uid"], "before": current, "after": after,
                          "hits": len(pat.findall(current))})
    result = {"find": find, "replacement": replacement, "messages": len(items),
              "hits": sum(i["hits"] for i in items), "left_out_out_of_date": out_of_date, "items": items}
    if not apply:
        return result
    why = (reason or "").strip() or REPLACE_REASON % (find, replacement)
    kind = "typed" if (reason or "").strip() else "standard"
    for i in items:
        translate.correct(db, case_id=case_id, translation_id=i["translation_id"], text=i["after"], reason=why,
                          user=user, reason_kind=kind)
    result["saved"] = len(items)
    return result


def confirm_many(db, *, case_id, translation_ids, user) -> dict:
    """Mark a stretch reviewed: each translation checked against its original and it stands. Returns true counts:
    marked, and left out by reason."""
    conn = db.connection()
    ids = list(dict.fromkeys(str(i) for i in translation_ids))
    rows = {str(r.id): r for r in conn.execute(text(
        "SELECT id, source_key FROM phone_translations WHERE case_id = CAST(:c AS uuid) AND id = ANY(CAST(:i AS "
        "uuid[]))"), {"c": str(case_id), "i": ids})}
    shown = translate.latest_for(conn, case_id, "message", [r.source_key for r in rows.values()])
    counts = {"asked": len(ids), "marked": 0, "left_out": {"not_in_case": 0, "not_current": 0, "out_of_date": 0}}
    for i in ids:
        r = rows.get(i)
        t = shown.get(str(r.source_key)) if r is not None else None
        if r is None:
            counts["left_out"]["not_in_case"] += 1
        elif t is None or t["id"] != i or t["state"] != "done" or t["outcome"] != "translated":
            counts["left_out"]["not_current"] += 1
        elif t["stale"]:
            counts["left_out"]["out_of_date"] += 1
        else:
            translate.confirm(db, case_id=case_id, translation_id=i, user=user,
                              note="Marked reviewed with a stretch of the conversation")
            counts["marked"] += 1
    return counts
