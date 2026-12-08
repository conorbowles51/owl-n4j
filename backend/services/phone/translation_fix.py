"""Fixing a case's translations before they go to counsel (pd-trans, 3 Dec 2026).

Three things are stored apart and never mixed:

- the machine's English, ``phone_translations.text``, never changed;
- a person's correction of one line, ``phone_translations.corrected_*`` (``translate.correct``), with its reason and
  a decision in the case ledger;
- a person's word rule, ``phone_translation_rules`` ("taller" as "garage"), which changes the English of every line
  of the case whose original uses the word and whose machine English has the machine's word for it. Each change a
  rule makes is saved through ``translate.correct`` too, marked with the rule.

Every change to the English in use is a row of ``phone_translation_edits`` (before, after, who, when), so each one
can be undone: a line goes back to what it was before, and a rule's undo puts back each line it changed that nobody
has changed since (a line changed since is counted and left as it is, with words).

Only the English in use (the correction, else the machine's) is searched and exported: ``translate.out`` gives it as
``effective_text`` and search reads ``corrected_text_folded`` before ``text_folded``.
"""
from __future__ import annotations

import json
import math
import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import text

from services.phone import translate as TR
from services.phone import translation_doubts as D

MAX_WORD = 60
MAX_ENGLISH = 200
WORDS_SHOWN = 12
LINES_PAGE = 50
EDIT_REASON = "Corrected in place with the original beside it"
UNDO_REASON = "Undid a change to the English: back to what it was before"
RULE_REASON = 'Word rule: "%s" as "%s"'
RULE_UNDO_REASON = 'Undid the word rule "%s" as "%s"'

# Measured 30 Nov 2026 on this server (translate.AUTO_BATCH): a translation child takes about 28 s to start, then
# about 28.5 s per 1,000 characters of Spanish, with 2 threads. Translation runs here, so it costs no money.
START_SECONDS = 28.0
SECONDS_PER_1000_CHARS = 28.5


class FixError(ValueError):
    status = 422


def estimate_seconds(items: int, chars: int, per_child: int = TR.BATCH) -> int:
    """How long translating ``items`` texts of ``chars`` characters takes on this server, from the measured rate."""
    if items <= 0:
        return 0
    return int(round(math.ceil(items / per_child) * START_SECONDS + chars / 1000.0 * SECONDS_PER_1000_CHARS))


def duration_words(seconds: int) -> str:
    if seconds < 60:
        return "about %d seconds" % max(5, int(round(seconds / 5.0) * 5))
    if seconds < 3600:
        m = int(round(seconds / 60.0))
        return "about %d minute%s" % (m, "" if m == 1 else "s")
    h = seconds / 3600.0
    return "about %s hours" % (("%.1f" % h).rstrip("0").rstrip(".") if h < 10 else "%d" % round(h))


# ---- one line's mark -----------------------------------------------------------------------------------------------

def mark(t: dict, rule: dict | None = None) -> dict:
    """Whose English a line shows, in the words the screens and the export use:

    - ``machine``: "Machine"; ``unsure``: "Machine, unsure of “taller”" (the model's own confidence);
    - ``person``: "Corrected by <name>", the machine's English kept as ``was``;
    - ``rule``: "Rule: “feria” as “cash”", the machine's English kept as ``was``;
    - ``checked``: "Checked by <name>" (a person said the machine's English is right).
    """
    if not t or t.get("state") != "done" or t.get("outcome") != "translated":
        return {"kind": None, "words": None, "was": None, "doubts": []}
    was = t.get("text") if t.get("corrected_text") is not None else None
    doubts = D.doubt_words(t)
    origin = (t.get("origin") or {}).get("state")
    if t.get("corrected_text") is not None and origin == "corrected":
        if t.get("rule_id") and rule:
            return {"kind": "rule", "words": 'Rule: “%s” as “%s”' % (rule["source_word"], rule["english"]),
                    "was": was, "doubts": [], "rule_id": str(t["rule_id"]), "by": rule.get("created_by_name")}
        return {"kind": "person", "words": "Corrected by %s" % (t.get("corrected_by") or "a person"), "was": was,
                "doubts": [], "by": t.get("corrected_by"), "at": t.get("corrected_at")}
    if origin == "confirmed":
        return {"kind": "checked", "words": "Checked by %s" % (t.get("confirmed_by") or "a person"), "was": was,
                "doubts": [], "by": t.get("confirmed_by"), "at": t.get("confirmed_at")}
    if D.unsure(t) and doubts:
        return {"kind": "unsure", "words": "Machine, unsure of “%s”" % doubts[0]["es"], "was": None,
                "doubts": doubts}
    return {"kind": "machine", "words": "Machine", "was": None, "doubts": []}


def rules_by_id(conn, case_id, ids) -> dict:
    ids = sorted({str(i) for i in ids if i})
    if not ids:
        return {}
    return {str(r.id): dict(r._mapping) for r in conn.execute(text(
        "SELECT * FROM phone_translation_rules WHERE case_id = CAST(:c AS uuid) AND id = ANY(CAST(:i AS uuid[]))"),
        {"c": str(case_id), "i": ids})}


def with_marks(conn, case_id, translations: dict) -> dict:
    """``translate.latest_for`` output with each line's ``mark``."""
    rules = rules_by_id(conn, case_id, [t.get("rule_id") for t in translations.values() if t])
    for t in translations.values():
        if t:
            t["mark"] = mark(t, rules.get(t.get("rule_id") or ""))
    return translations


# ---- the edit log, and undo ----------------------------------------------------------------------------------------

def _log(conn, case_id, translation_id, kind, before, after, user, rule_id=None):
    conn.execute(text(
        "INSERT INTO phone_translation_edits (case_id, translation_id, kind, rule_id, before_text, after_text, user_id, "
        "user_name) VALUES (CAST(:c AS uuid), CAST(:t AS uuid), :k, CAST(:r AS uuid), :b, :a, CAST(:u AS uuid), :n)"),
        {"c": str(case_id), "t": str(translation_id), "k": kind, "r": str(rule_id) if rule_id else None, "b": before,
         "a": after, "u": str(getattr(user, "id", None)) if getattr(user, "id", None) else None,
         "n": getattr(user, "name", None) or getattr(user, "email", None)})


def _row(db, case_id, translation_id):
    return TR._review_row(db, case_id, translation_id)


def _set(db, row, value, user, reason, rule_id=None, kind="person"):
    """Make ``value`` the English in use of ``row`` (None: back to the machine's), logged so it can be undone."""
    before = row.corrected_text
    if value is None:
        if before is None:
            return False
        _clear(db, row, user, reason)
    else:
        if value == (before if before is not None else row.text):
            return False
        TR.correct(db, case_id=row.case_id, translation_id=row.id, text=value, reason=reason, user=user,
                   reason_kind="standard" if kind != "person" or reason == EDIT_REASON else "typed",
                   edit_kind=kind, rule_id=rule_id)
    return True


def _clear(db, row, user, reason):
    """Back to the machine's English: the correction is taken away, recorded in the case ledger; the machine's
    English was never changed."""
    from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
    from services.financial import decisions
    from services.phone import machine_text as MT
    before = row.corrected_text or ""
    decisions.record(db, case_id=row.case_id, subject=row, subject_type=AdjudicationSubject.phone_translation,
                     decision=AdjudicationDecision.correct_machine_text, reason=reason, actor=MT._actor(user),
                     before={"text_sha256": TR.sha256_text(before), "chars": len(before), "corrected": True},
                     after={"text_sha256": TR.sha256_text(row.text or ""), "chars": len(row.text or ""),
                            "corrected": False},
                     reason_kind="standard")
    for col in ("corrected_text", "corrected_text_folded", "corrected_at", "corrected_by_name",
                "corrected_by_user_id", "correction_reason", "correction_decision_id"):
        setattr(row, col, None)
    db.flush()
    db.execute(text("UPDATE phone_translations SET rule_id = NULL WHERE id = :i"), {"i": row.id})
    _log(db.connection(), row.case_id, row.id, "undo", before, None, user)


def correct_line(db, *, case_id, translation_id, value: str, user, reason: str = "") -> dict:
    """A person's own English for one line, in place. The machine's English stays as made and stays shown."""
    row = _row(db, case_id, translation_id)
    value = (value or "").strip()
    if not value:
        raise FixError("Type the English. To say the machine's English is right, choose It is right.")
    if not _set(db, row, value, user, (reason or "").strip() or EDIT_REASON):
        raise FixError("The English is unchanged.")
    db.flush()
    return {"id": str(row.id)}


def undo_line(db, *, case_id, translation_id, user) -> dict:
    """Undo the latest change to one line's English: it goes back to what it was before that change."""
    row = _row(db, case_id, translation_id)
    conn = db.connection()
    last = conn.execute(text(
        "SELECT id, before_text, after_text FROM phone_translation_edits WHERE translation_id = :t AND kind <> 'undo' "
        "AND undone_at IS NULL ORDER BY id DESC LIMIT 1"), {"t": row.id}).first()
    if last is None:
        if row.corrected_text is None:
            raise FixError("This line shows the machine's English. There is nothing to undo.")
        # a correction made before changes were logged: back to the machine's English
        last = type("E", (), {"id": None, "before_text": None, "after_text": row.corrected_text})()
    if row.corrected_text != last.after_text:
        raise FixError("This line was changed again since. Undo the later change first.")
    before_rule = None
    if last.before_text is not None:
        before_rule = conn.execute(text(
            "SELECT rule_id FROM phone_translation_edits WHERE translation_id = :t AND after_text = :a AND kind <> 'undo' "
            "AND id < :i ORDER BY id DESC LIMIT 1"), {"t": row.id, "a": last.before_text, "i": last.id or 0}).scalar()
    _set(db, row, last.before_text, user, UNDO_REASON, rule_id=before_rule, kind="undo")
    if last.id is not None:
        conn.execute(text("UPDATE phone_translation_edits SET undone_at = now(), undone_by_name = :n WHERE id = :i"),
                     {"i": last.id, "n": getattr(user, "name", None)})
    db.flush()
    return {"id": str(row.id), "english": row.corrected_text if row.corrected_text is not None else row.text}


def confirm_line(db, *, case_id, translation_id, user) -> dict:
    """"It is right": a person checked the machine's English against the original."""
    return TR.confirm(db, case_id=case_id, translation_id=translation_id, user=user,
                      note="Checked on the translations screen")


# ---- word rules ----------------------------------------------------------------------------------------------------

def _word_re(word: str, flags=re.IGNORECASE):
    return re.compile(r"(?<!\w)%s(?!\w)" % re.escape(word), flags)


def _shape(like: str, new: str) -> str:
    """The replacement in the case of the word it replaces: "Workshop" -> "Garage", "WORKSHOP" -> "GARAGE"."""
    if like.isupper() and len(like) > 1:
        return new.upper()
    if like[:1].isupper():
        return new[:1].upper() + new[1:]
    return new


def _current_lines(conn, case_id, source_word: str):
    """The case's current machine translations (latest finished one per source, not out of date) whose original
    uses ``source_word`` as a whole word, any case."""
    pat = r"\m%s\M" % re.sub(r"([\\.^$|?*+()\[\]{}])", r"\\\1", source_word.lower())
    rows = conn.execute(text(
        "SELECT DISTINCT ON (t.source_type, t.source_key) t.id, t.source_type, t.source_key, t.text, t.corrected_text, "
        "t.source_sha256, t.state, t.outcome FROM phone_translations t WHERE t.case_id = CAST(:c AS uuid) AND "
        "t.state = 'done' AND t.source_type = 'message' ORDER BY t.source_type, t.source_key, t.finished_at DESC, t.id"),
        {"c": str(case_id)}).fetchall()
    rows = [r for r in rows if r.outcome == "translated"]
    if not rows:
        return []
    keys = [str(r.source_key) for r in rows]
    bodies = {str(k): b for k, b in conn.execute(text(
        "SELECT event_uid, body FROM pv_comm_event WHERE case_id = CAST(:c AS uuid) AND event_uid = ANY(CAST(:k AS "
        "uuid[])) AND lower(body) ~ :p"), {"c": str(case_id), "k": keys, "p": pat})}
    return [(r, bodies[str(r.source_key)]) for r in rows
            if str(r.source_key) in bodies and r.source_sha256 == TR.sha256_text(bodies[str(r.source_key)])]


def rule_preview(conn, *, case_id, source_word: str, machine_english: str, english: str) -> dict:
    """What a rule would change, before it is saved: each line whose original uses the word, its English before and
    after; lines whose English does not have the machine's word are listed apart to check by hand."""
    source_word, machine_english, english = (x.strip() if x else "" for x in (source_word, machine_english, english))
    if not source_word or not machine_english or not english:
        raise FixError("Name the word as written, the machine's English for it, and your English.")
    if max(len(source_word), len(machine_english)) > MAX_WORD or len(english) > MAX_ENGLISH:
        raise FixError("A word rule is for a word or a short phrase. Correct a longer passage line by line.")
    if machine_english.lower() == english.lower():
        raise FixError("Your English is the same as the machine's.")
    pat = _word_re(machine_english)
    items, left = [], []
    for r, body in _current_lines(conn, case_id, source_word):
        current = r.corrected_text if r.corrected_text is not None else (r.text or "")
        if pat.search(current):
            after = pat.sub(lambda m: _shape(m.group(0), english), current)
            items.append({"translation_id": str(r.id), "event_uid": str(r.source_key), "original": body,
                          "before": current, "after": after})
        else:
            left.append({"translation_id": str(r.id), "event_uid": str(r.source_key), "original": body,
                         "english": current})
    return {"source_word": source_word, "machine_english": machine_english, "english": english,
            "lines": len(items), "left": len(left), "items": items, "left_items": left[:50]}


def make_rule(db, *, case_id, source_word: str, machine_english: str, english: str, user,
              language: str = "es") -> dict:
    """Save a word rule and apply it to every line it fits, each change logged so the rule can be undone."""
    conn = db.connection()
    p = rule_preview(conn, case_id=case_id, source_word=source_word, machine_english=machine_english,
                     english=english)
    if not p["lines"]:
        raise FixError("No line of this case has “%s” in its original and “%s” in its English. Nothing was saved."
                       % (p["source_word"], p["machine_english"]))
    from services.phone import fold as F
    rid = uuid.uuid4()
    conn.execute(text(
        "INSERT INTO phone_translation_rules (id, case_id, language, source_word, source_folded, machine_english, "
        "english, created_by_user_id, created_by_name) VALUES (:i, CAST(:c AS uuid), :l, :w, :f, :m, :e, "
        "CAST(:u AS uuid), :n)"),
        {"i": rid, "c": str(case_id), "l": language, "w": p["source_word"], "f": F.fold(p["source_word"]),
         "m": p["machine_english"], "e": p["english"],
         "u": str(user.id) if getattr(user, "id", None) else None, "n": getattr(user, "name", None)})
    why = RULE_REASON % (p["source_word"], p["english"])
    changed = 0
    for i in p["items"]:
        row = _row(db, case_id, i["translation_id"])
        changed += bool(_set(db, row, i["after"], user, why, rule_id=rid, kind="rule"))
    conn.execute(text("UPDATE phone_translation_rules SET lines_changed = :n, lines_left = :l WHERE id = :i"),
                 {"n": changed, "l": p["left"], "i": rid})
    db.flush()
    return {"rule_id": str(rid), "changed": changed, "left": p["left"], "source_word": p["source_word"],
            "english": p["english"]}


def undo_rule(db, *, case_id, rule_id, user) -> dict:
    """Undo a word rule: each line it changed goes back, unless someone changed that line since (counted, left)."""
    conn = db.connection()
    rule = conn.execute(text("SELECT * FROM phone_translation_rules WHERE id = CAST(:i AS uuid) AND case_id = "
                             "CAST(:c AS uuid)"), {"i": str(rule_id), "c": str(case_id)}).first()
    if rule is None:
        raise LookupError("This word rule is not in this case.")
    if rule.undone_at is not None:
        raise FixError("This word rule was already undone.")
    edits = conn.execute(text(
        "SELECT id, translation_id, before_text, after_text FROM phone_translation_edits WHERE rule_id = :r AND kind = "
        "'rule' AND undone_at IS NULL ORDER BY id"), {"r": rule.id}).fetchall()
    back, kept = 0, 0
    why = RULE_UNDO_REASON % (rule.source_word, rule.english)
    for e in edits:
        row = _row(db, case_id, e.translation_id)
        if row.corrected_text != e.after_text:
            kept += 1
            continue
        _set(db, row, e.before_text, user, why, kind="undo")
        conn.execute(text("UPDATE phone_translation_edits SET undone_at = now(), undone_by_name = :n WHERE id = :i"),
                     {"i": e.id, "n": getattr(user, "name", None)})
        back += 1
    conn.execute(text("UPDATE phone_translation_rules SET undone_at = now(), undone_by_user_id = CAST(:u AS uuid), "
                      "undone_by_name = :n WHERE id = :i"),
                 {"i": rule.id, "u": str(user.id) if getattr(user, "id", None) else None,
                  "n": getattr(user, "name", None)})
    db.flush()
    return {"rule_id": str(rule.id), "undone": back, "kept": kept}


# ---- the Translations page -----------------------------------------------------------------------------------------

_CURRENT = ("FROM (SELECT DISTINCT ON (t.source_type, t.source_key) t.* FROM phone_translations t WHERE t.case_id = "
            "CAST(:c AS uuid) AND t.state = 'done' ORDER BY t.source_type, t.source_key, t.finished_at DESC, t.id) t "
            "WHERE t.outcome = 'translated'")


def counts(conn, case_id) -> dict:
    """True counts over the case's current translations: translated, corrected by a person, changed by a rule,
    checked, unsure (not corrected nor checked), not scored yet, and words to check."""
    r = conn.execute(text(
        "SELECT count(*) AS translated, count(*) FILTER (WHERE corrected_text IS NOT NULL AND rule_id IS NULL) AS "
        "person, count(*) FILTER (WHERE corrected_text IS NOT NULL AND rule_id IS NOT NULL) AS rule, "
        "count(*) FILTER (WHERE confirmed_at IS NOT NULL AND corrected_text IS NULL) AS checked, "
        "count(*) FILTER (WHERE doubt_scorer IS NULL) AS unscored, "
        "array_agg(DISTINCT detected_language_name) AS languages " + _CURRENT),
        {"c": str(case_id), "u": D.UNSURE_BELOW}).first()
    words = words_to_check(conn, case_id, limit=None)
    return {"translated": int(r.translated or 0), "corrected_by_person": int(r.person or 0),
            "changed_by_rule": int(r.rule or 0), "checked": int(r.checked or 0),
            "unsure": len(_open_unsure(conn, case_id)),
            "not_scored_yet": int(r.unscored or 0), "words_to_check": len(words["open"]),
            "languages": sorted(x for x in (r.languages or []) if x), "unsure_below": D.UNSURE_BELOW}


def _open_unsure(conn, case_id, thread_key: str | None = None) -> list:
    """The case's open unsure lines (nobody corrected or checked them) with a doubt under the threshold that is not a
    copy (``D.copied``: web names and near-copies are left out also on lines scored before r3), each with its
    lowest such probability. Message lines carry where they sit for ordering."""
    q = ("SELECT t.id, t.doubts, ev.sort_instant " + _CURRENT.replace(
        ") t WHERE", ") t LEFT JOIN pv_comm_event ev ON t.source_type = 'message' AND ev.case_id = t.case_id AND "
        "ev.event_uid = t.source_key WHERE") + " AND t.doubt_min < :u AND t.corrected_text IS NULL AND "
         "t.confirmed_at IS NULL" + (" AND t.source_type = 'message' AND ev.thread_key = :k" if thread_key else ""))
    out = []
    for r in conn.execute(text(q), {"c": str(case_id), "u": D.UNSURE_BELOW, "k": thread_key}):
        if r.doubts is None:  # scored lines always keep their doubts; an old row without them stays as it was
            out.append({"id": r.id, "min": 0.0, "doubts": [], "at": r.sort_instant})
            continue
        m = D.effective_min(r.doubts)
        if m is not None and m < D.UNSURE_BELOW:
            out.append({"id": r.id, "min": m, "doubts": r.doubts, "at": r.sort_instant})
    return out


def words_to_check(conn, case_id, limit: int | None = WORDS_SHOWN) -> dict:
    """Words the machine was unsure of in two or more open lines, most lines first, with the machine's English for
    each (its most common one), and the case's word rules in force (each with Undo)."""
    pairs = {}
    for line in _open_unsure(conn, case_id):
        for d in {((d.get("es") or "").lower(), d.get("en")) for d in line["doubts"]
                  if float(d.get("p", 1)) < D.UNSURE_BELOW and len(d.get("es") or "") > 1 and not D.copied(d)}:
            pairs[d] = pairs.get(d, 0) + 1
    by = {}
    for (es, en), n in pairs.items():
        w = by.setdefault(es, {"es": es, "lines": 0, "english": {}})
        w["lines"] += n
        w["english"][en] = w["english"].get(en, 0) + n
    rules = conn.execute(text(
        "SELECT id, source_word, source_folded, machine_english, english, lines_changed, lines_left, created_by_name, "
        "created_at FROM phone_translation_rules WHERE case_id = CAST(:c AS uuid) AND undone_at IS NULL ORDER BY "
        "created_at DESC"), {"c": str(case_id)}).fetchall()
    ruled = {r.source_word.lower() for r in rules}
    open_ = [{"es": w["es"], "machine_english": max(w["english"].items(), key=lambda kv: (kv[1], kv[0]))[0],
              "lines": w["lines"]} for w in by.values() if w["lines"] >= 2 and w["es"] not in ruled]
    open_.sort(key=lambda w: (-w["lines"], w["es"]))
    return {"open": open_ if limit is None else open_[:limit], "open_total": len(open_),
            "rules": [{"rule_id": str(r.id), "es": r.source_word, "machine_english": r.machine_english,
                       "english": r.english, "lines": int(r.lines_changed), "left": int(r.lines_left),
                       "by": r.created_by_name, "at": r.created_at.isoformat() if r.created_at else None}
                      for r in rules]}


def unsure_lines(conn, case_id, *, offset: int = 0, limit: int = LINES_PAGE, thread_key: str | None = None) -> dict:
    """Lines the machine was unsure of that nobody has corrected or checked, most doubtful first, each with its
    original, the machine's English, the doubtful word, and where it is (phone, chat, time in the case zone)."""
    from services.phone import readings, streams
    from services.phone import time_display as T
    lines = [x for x in _open_unsure(conn, case_id, thread_key) if x["at"] is not None]
    lines.sort(key=lambda x: (x["min"], x["at"], str(x["id"])))
    total = len(lines)
    page = lines[max(0, offset):max(0, offset) + max(1, min(limit, 200))]
    order = {str(x["id"]): i for i, x in enumerate(page)}
    rows = sorted(conn.execute(text(
        "SELECT t.id, t.source_key, t.text, t.doubts, t.doubt_min, ev.body, ev.thread_key, ev.extraction_id, "
        "ev.sort_instant, ev.locator FROM phone_translations t JOIN pv_comm_event ev ON ev.case_id = t.case_id AND "
        "ev.event_uid = t.source_key WHERE t.id = ANY(CAST(:ids AS uuid[]))"),
        {"ids": list(order)}).fetchall(), key=lambda r: order[str(r.id)]) if page else []
    zone = streams.the_case_zone(conn, str(case_id))["name"]
    tags = readings.phone_tags(conn, str(case_id))
    titles = streams.thread_titles(conn, str(case_id), sorted({r.thread_key for r in rows if r.thread_key}))
    items = []
    for r in rows:
        tag = (tags.get(str(r.extraction_id)) or {}).get("tag") or "Phone"
        title = (titles.get(r.thread_key) or {}).get("title") or "a chat"
        words = D.doubt_words({"doubts": r.doubts})
        items.append({"translation_id": str(r.id), "event_uid": str(r.source_key), "thread_key": r.thread_key,
                      "extraction_id": str(r.extraction_id), "original": r.body, "english": r.text,
                      "doubts": words, "word": words[0]["es"] if words else None,
                      "where": "%s · chat with %s · %s" % (tag, title, T.format_full(r.sort_instant, zone)),
                      "locator": r.locator})
    return {"total": total, "offset": offset, "items": items, "zone": zone}


# ---- translating the rest ------------------------------------------------------------------------------------------

def rest_of_thread(conn, case_id, thread_key) -> dict:
    """Before anything starts: how many messages of the conversation have English, how many would be translated,
    how long that takes here and what it costs (nothing: it runs on this server)."""
    counts_ = TR.request_thread(conn, case_id, thread_key, dry_run=True)
    with_text = counts_["in_conversation"] - counts_["left_out"]["no_text"] - counts_["left_out"]["call_or_system"]
    seconds = estimate_seconds(counts_["queued"], counts_["chars"])
    # a line already in English has English: it is counted with the translated ones, never as still to do
    return {"messages_with_text": with_text,
            "with_english": counts_["left_out"]["already_translated"] + counts_["left_out"]["already_english"],
            "waiting": counts_["left_out"]["already_waiting"], "to_translate": counts_["queued"],
            "chars": counts_["chars"], "seconds": seconds, "duration_words": duration_words(seconds),
            "cost_usd": 0.0}


# ---- the case setting ----------------------------------------------------------------------------------------------

MODES = ("every", "asked")
MODE_WORDS = {"every": "Every Spanish message, as each phone is read",
              "asked": "Only when someone asks"}


def mode(conn, case_id) -> str:
    """"every" (no row: the behaviour since 30 Nov) or "asked"."""
    m = conn.execute(text("SELECT mode FROM phone_translation_settings WHERE case_id = CAST(:c AS uuid)"),
                     {"c": str(case_id)}).scalar()
    return m or "every"


def setting(conn, case_id) -> dict:
    """The case setting with what the other choice would mean: messages not yet translated, the time to translate
    them here, and the cost (none)."""
    r = conn.execute(text("SELECT mode, set_by_name, set_at FROM phone_translation_settings WHERE case_id = "
                          "CAST(:c AS uuid)"), {"c": str(case_id)}).first()
    left = conn.execute(text(
        "SELECT count(*) AS n, coalesce(sum(coalesce(length(ev.body), l.letters)), 0) AS chars FROM phone_text_languages l "
        "LEFT JOIN pv_comm_event ev ON l.source_type = 'message' AND ev.case_id = l.case_id AND ev.event_uid = "
        "l.source_key WHERE l.case_id = "
        "CAST(:c AS uuid) AND l.outcome = 'other' AND l.language = 'es' AND NOT EXISTS (SELECT 1 FROM phone_translations "
        "t WHERE t.case_id = l.case_id AND t.source_type = l.source_type AND t.source_key = l.source_key AND t.state = "
        "'done' AND t.outcome = 'translated' AND t.source_sha256 = l.source_sha256)"), {"c": str(case_id)}).first()
    n, chars = int(left.n or 0), int(left.chars or 0)
    seconds = estimate_seconds(n, chars, per_child=TR.AUTO_BATCH)
    m = r.mode if r else "every"
    return {"mode": m, "words": MODE_WORDS[m], "set_by": r.set_by_name if r else None,
            "set_at": r.set_at.isoformat() if r and r.set_at else None, "default": r is None,
            "untranslated": {"messages": n, "chars": chars}, "estimate": {"seconds": seconds, "cost_usd": 0.0,
                                                                          "words": duration_words(seconds)},
            "choices": [{"mode": k, "words": MODE_WORDS[k]} for k in MODES]}


def set_mode(conn, case_id, value: str, user) -> None:
    if value not in MODES:
        raise FixError("Choose every Spanish message, or only when someone asks.")
    conn.execute(text(
        "INSERT INTO phone_translation_settings (case_id, mode, set_by_user_id, set_by_name, set_at) VALUES "
        "(CAST(:c AS uuid), :m, CAST(:u AS uuid), :n, now()) ON CONFLICT (case_id) DO UPDATE SET mode = EXCLUDED.mode, "
        "set_by_user_id = EXCLUDED.set_by_user_id, set_by_name = EXCLUDED.set_by_name, set_at = now()"),
        {"c": str(case_id), "m": value, "u": str(user.id) if getattr(user, "id", None) else None,
         "n": getattr(user, "name", None)})


def translated_chats(conn, case_id, limit: int = 60) -> dict:
    """The chats with English, most translated lines first: lines translated, lines still "machine, unsure", the
    phone tag and the chat's title. For choosing what goes to counsel."""
    from services.phone import readings, streams
    q = ("SELECT ev.thread_key, ev.extraction_id, count(*) AS n, count(*) FILTER (WHERE t.doubt_min < :u AND "
         "t.corrected_text IS NULL AND t.confirmed_at IS NULL) AS unsure, count(*) FILTER (WHERE t.corrected_text IS "
         "NULL AND t.confirmed_at IS NULL) AS unchecked " +
         _CURRENT.replace(") t WHERE", ") t JOIN pv_comm_event ev ON ev.case_id = t.case_id AND ev.event_uid = "
                                       "t.source_key WHERE") +
         " AND t.source_type = 'message' AND ev.thread_key IS NOT NULL GROUP BY 1, 2")
    rows = conn.execute(text(q + " ORDER BY 3 DESC, 1 LIMIT :n"),
                        {"c": str(case_id), "u": D.UNSURE_BELOW, "n": limit}).fetchall()
    total = int(conn.execute(text("SELECT count(*) FROM (%s) x" % q), {"c": str(case_id), "u": D.UNSURE_BELOW})
                .scalar() or 0)
    tags = readings.phone_tags(conn, str(case_id))
    titles = streams.thread_titles(conn, str(case_id), [r.thread_key for r in rows])
    return {"total": total, "items": [
        {"thread_key": r.thread_key, "extraction_id": str(r.extraction_id),
         "tag": (tags.get(str(r.extraction_id)) or {}).get("tag") or "Phone",
         "title": (titles.get(r.thread_key) or {}).get("title") or "a chat", "lines": int(r.n),
         "unsure": int(r.unsure), "unchecked": int(r.unchecked)} for r in rows]}
