"""The language of every phone message and machine text, identified by itself, so that every text not in English is
translated (lx-mediaauto, 30 Nov 2026).

The detector is the one translations use (lingua, all its languages), run in a child that refuses every outbound
connection (``derive.GUARD``). What was measured on live messages on 30 Nov decides the rule:

- Informal Spanish is often identified as another language when a message is read alone ("Grasías i du ya comió"
  as Tagalog, "Bien bien i ud Madresita" as Esperanto, "Si grasias madresita" as Swahili). So a short message is
  read with its conversation: the language of the whole conversation, when it is identified with confidence and is
  plausible for the message, is the message's language, and the row says it was decided over the conversation.
- Mail written as a web page was identified as Yoruba or French at full confidence from its markup, and a bare link
  as Xhosa or Esperanto. So markup, links, addresses and digits are taken out before the language is identified,
  and a text with fewer than ``MIN_LETTERS`` letters left is "too short to identify".
- The detector has no Amharic (nor Tigrinya, nor Haitian Creole): a text mostly in Ethiopic script is identified as
  Amharic by its script, and says so.

Each row keeps the SHA-256 of the text it was identified from, the detector and its version, and ``RULE_VERSION``;
a corrected text, or a new rule, is identified again. A text identified as a language with a translation model on
this server is queued for translation (``automatic``, with the language given and why); one with no model is counted
and named on screen.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import subprocess
import sys
import time
import uuid

from sqlalchemy import text

from services.phone import derive
from services.phone import translate as TR
from services.phone import translate_models as M

log = logging.getLogger(__name__)

# r2 (30 Nov): a transcript also takes the language the speech model heard in its recording (Spanish voice notes
# were "unsure" over their transcript alone, top language Spanish at 0.41 and 0.69)
RULE_VERSION = "r2"
DETECTOR = "lingua"
MIN_LETTERS = 12
MIN_LETTERS_IN_CONVERSATION = 4
LONG_LETTERS = 60
SURE = 0.5
SURE_ALONE = 0.7
PLAUSIBLE = 0.02
THREAD_CHARS = 20_000
STEP_SECONDS = 20
THREADS_PER_STEP = 40
MESSAGES_PER_STEP = 3000
CHILD_TIMEOUT = 1800
# a message longer than this, or written as a web page, is identified but not translated by itself: its translation
# would be of markup or would hold the reading thread for many minutes; a person can still ask for it
AUTO_TRANSLATE_MAX_CHARS = 4000

SCRIPTS = {"am": ("Amharic", (0x1200, 0x139F), "identified by its Ethiopic script; Tigrinya is written in the same "
                                                "script")}

_TAG = re.compile(r"<[^>]{0,2000}>")
_BLOCK = re.compile(r"<(style|script|head)\b.*?</\1\s*>", re.S | re.I)
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w.-]+\.(?:com|net|org|me|ly|io|co|gl|be|us)(?:/\S*)?", re.I)
_MAIL = re.compile(r"\S+@\S+")
_NOT_LETTER = re.compile(r"[^\w']+|[\d_]+")

_last = {"at": 0.0}


def looks_like_html(value: str) -> bool:
    return len(_TAG.findall(value[:20000])) >= 3


def clean(value: str) -> dict:
    """The words the language is identified from: markup, links, addresses, digits and symbols taken out."""
    import unicodedata
    # styled letters (mathematical bold and the like, common in forwarded adverts) read as the plain letters
    v = unicodedata.normalize("NFKC", value or "")
    is_html = looks_like_html(v)
    if is_html:
        v = html.unescape(_TAG.sub(" ", _BLOCK.sub(" ", v)))
    v = _MAIL.sub(" ", _URL.sub(" ", v))
    v = " ".join(_NOT_LETTER.sub(" ", v).split())
    letters = sum(ch.isalpha() for ch in v)
    damaged = (value or "").count("\ufffd") >= 3
    script = None
    for iso, (_name, (lo, hi), _w) in SCRIPTS.items():
        if letters and sum(lo <= ord(ch) <= hi for ch in v) > letters / 2:
            script = iso
    return {"text": v, "letters": letters, "html": is_html, "damaged": damaged, "script": script}


def decide(vals, letters, script=None, thread=None, html=False, damaged=False, heard=None) -> dict:
    """The language of one text. ``vals``: [[iso, name, confidence], ...] for the text alone, highest first;
    ``thread``: [iso, name, confidence] for its whole conversation, or None; ``heard``: for a transcript, the language
    the speech model heard in the recording (an ISO code), or None. Returns {"outcome": english | other | unsure |
    too_short, "language", "language_name", "confidence", "decided_over"}."""
    def out(outcome, top=None, over=None):
        return {"outcome": outcome, "language": top[0] if top else None, "language_name": top[1] if top else None,
                "confidence": round(float(top[2]), 4) if top else None, "decided_over": over}
    # mail written as a web page was identified from what is left of its markup (Yoruba, French, Tagalog at full
    # confidence on 30 Nov), and damaged text from its stray letters: neither is named as a language
    if html:
        return out("web_page")
    if damaged:
        return out("damaged")
    if script:
        return out("other", [script, SCRIPTS[script][0], 1.0], "script")
    if letters < MIN_LETTERS_IN_CONVERSATION:
        return out("too_short")
    top = vals[0] if vals else None
    v = {iso: c for iso, _n, c in vals or []}
    en = v.get("en", 0.0)
    # a line the phone wrote in English ("Incoming Call", "Eduardo joined the group") stays English in a Spanish
    # conversation: the conversation decides only for a text that does not lean English alone
    leans_english = bool(top and top[0] == "en")
    if letters < MIN_LETTERS:
        # a short text is read only with its conversation: alone its letters are too few to tell languages apart
        if (thread and thread[2] >= SURE and thread[0] != "en" and v.get(thread[0], 0.0) >= PLAUSIBLE and en < SURE
                and not leans_english):
            return out("other", [thread[0], thread[1], v.get(thread[0], 0.0)], "conversation")
        if thread and thread[2] >= SURE and thread[0] == "en" and en >= 0.1:
            return out("english", ["en", "English", en], "conversation")
        return out("too_short")
    if top and top[0] == "en" and top[2] >= SURE:
        return out("english", top, "message")
    if top and top[0] != "en" and top[2] >= SURE and letters >= LONG_LETTERS:
        return out("other", top, "message")
    if thread and thread[2] >= SURE:
        if thread[0] != "en" and v.get(thread[0], 0.0) >= PLAUSIBLE and en < SURE and not leans_english:
            return out("other", [thread[0], thread[1], v.get(thread[0], 0.0)], "conversation")
        if thread[0] == "en" and en >= 0.1:
            return out("english", ["en", "English", en], "conversation")
    # a transcript: the language heard in the recording decides, when the text alone finds it plausible and does
    # not lean English
    if heard and heard != "en" and v.get(heard, 0.0) >= PLAUSIBLE and en < SURE and not leans_english:
        name = next((n for iso, n, _c in vals if iso == heard), None) or M.PAIRS.get(heard, {}).get("language")
        return out("other", [heard, name or heard, v.get(heard, 0.0)], "recording")
    if heard == "en" and en >= 0.1 and not (top and top[0] != "en" and top[2] >= SURE):
        return out("english", ["en", "English", en], "recording")
    if top and top[0] != "en" and top[2] >= SURE_ALONE:
        return out("other", top, "message")
    if top and top[0] == "en" and top[2] >= 0.3:
        return out("english", top, "message")
    return out("unsure", top, "message")


_CHILD = derive.GUARD + r'''
import json, os, resource, sys
mb = int(os.environ.get("LOUPE_PHONE_DERIVE_MEMORY_MB", "6144"))
resource.setrlimit(resource.RLIMIT_AS, (mb * 1024 * 1024, mb * 1024 * 1024))
from importlib import metadata
req = json.load(sys.stdin)
from lingua import LanguageDetectorBuilder
det = LanguageDetectorBuilder.from_all_languages().build()
def values(t):
    out = []
    for x in det.compute_language_confidence_values(t):
        if x.value < 0.01 and out:
            break
        out.append([x.language.iso_code_639_1.name.lower(), x.language.name.title(), float(x.value)])
    return out
print(json.dumps({"detector_version": metadata.version("lingua-language-detector"),
                  "items": [values(t) if t else [] for t in req["items"]],
                  "threads": {k: (values(t)[:1] or [None])[0] for k, t in req["threads"].items()}}))
'''


def run_child(items: list, threads: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LOUPE_PHONE_DERIVE_MEMORY_MB")}
    env.update({"OMP_NUM_THREADS": "1"})
    r = subprocess.run([sys.executable, "-I", "-c", _CHILD], input=json.dumps({"items": items, "threads": threads}),
                       capture_output=True, text=True, timeout=CHILD_TIMEOUT, env=env)
    if r.returncode != 0:
        raise RuntimeError("language identification child failed: %s" % (r.stderr.strip().splitlines() or [""])[-1][:200])
    return json.loads(r.stdout.strip().splitlines()[-1])


# ---- the pass -----------------------------------------------------------------------------------------------------

def _unidentified_threads(conn, case_id, n):
    return [r[0] for r in conn.execute(text(
        "SELECT DISTINCT ev.thread_key FROM pv_comm_event ev WHERE ev.case_id = CAST(:c AS uuid) AND length(btrim("
        "coalesce(ev.body, ''))) > 0 AND NOT EXISTS (SELECT 1 FROM phone_text_languages l WHERE l.case_id = ev.case_id "
        "AND l.source_type = 'message' AND l.source_key = ev.event_uid AND l.rule_version = :rv) LIMIT :n"),
        {"c": case_id, "n": n, "rv": RULE_VERSION})]


def _messages(conn, case_id, threads):
    """The conversations' messages with text, those not yet identified first (a conversation of many thousand
    messages is worked through over several steps; the others give the conversation's language)."""
    keys = [t for t in threads if t is not None]
    rows = []
    if keys:
        rows += conn.execute(text(
            "SELECT ev.event_uid, ev.extraction_id, ev.thread_key, ev.body, EXISTS (SELECT 1 FROM phone_text_languages l "
            "WHERE l.case_id = ev.case_id AND l.source_type = 'message' AND l.source_key = ev.event_uid AND "
            "l.rule_version = :rv) AS identified FROM pv_comm_event ev WHERE ev.case_id = CAST(:c AS uuid) AND "
            "ev.thread_key = ANY(:t) AND length(btrim(coalesce(ev.body, ''))) > 0 ORDER BY 5, ev.thread_key, "
            "ev.sort_instant NULLS LAST, ev.event_uid LIMIT :lim"),
            {"c": case_id, "t": keys, "rv": RULE_VERSION, "lim": MESSAGES_PER_STEP * 4}).fetchall()
    if None in threads:
        rows += conn.execute(text(
            "SELECT ev.event_uid, ev.extraction_id, ev.thread_key, ev.body, false AS identified FROM pv_comm_event ev "
            "WHERE ev.case_id = CAST(:c AS uuid) AND ev.thread_key IS NULL AND length(btrim(coalesce(ev.body, ''))) > 0 "
            "AND NOT EXISTS (SELECT 1 FROM phone_text_languages l WHERE l.case_id = ev.case_id AND l.source_type = "
            "'message' AND l.source_key = ev.event_uid AND l.rule_version = :rv) LIMIT :n"),
            {"c": case_id, "rv": RULE_VERSION, "n": MESSAGES_PER_STEP}).fetchall()
    return rows


def _derived(conn, case_id, n):
    """Finished machine texts whose language is not identified for the text in effect now."""
    out = []
    for r in conn.execute(text(
            "SELECT d.id, d.extraction_id, coalesce(d.corrected_text, d.text) AS body, CASE WHEN d.kind = 'transcript' "
            "THEN d.language END AS heard FROM phone_derived_texts d WHERE "
            "d.case_id = CAST(:c AS uuid) AND d.state = 'done' AND length(btrim(coalesce(d.corrected_text, d.text, ''))) "
            "> 0 AND NOT EXISTS (SELECT 1 FROM phone_text_languages l WHERE l.case_id = d.case_id AND l.source_type = "
            "'derived_text' AND l.source_key = d.id AND l.rule_version = :rv AND l.source_sha256 = encode(sha256("
            "convert_to(coalesce(d.corrected_text, d.text), 'UTF8')), 'hex')) LIMIT :n"),
            {"c": case_id, "rv": RULE_VERSION, "n": n}):
        out.append(r)
    return out


def identify(sources, context=(), heard=None) -> list:
    """``sources``: [(source_type, key, extraction_id, thread_key or None, text)]; ``context``: [(thread_key, text)]
    of other messages of the same conversations; ``heard``: {key: the language the speech model heard} for
    transcripts. Returns one decision per source, with the detector's version; the texts of one conversation give
    its language together."""
    cleaned = [clean(t) for *_x, t in sources]
    threads = {}
    for tk, c in [(s[3], c) for s, c in zip(sources, cleaned) if s[0] == "message"] + [
            (tk, clean(t)) for tk, t in context]:
        if tk is not None and c["letters"] and not (c["html"] or c["damaged"]):
            cur = threads.get(tk, "")
            if len(cur) < THREAD_CHARS:
                threads[tk] = (cur + " " + c["text"])[:THREAD_CHARS]
    ask = [c["text"] if c["letters"] >= MIN_LETTERS_IN_CONVERSATION and not (c["script"] or c["html"] or c["damaged"])
           else "" for c in cleaned]
    got = run_child(ask, threads)
    out = []
    for (st, k, e, tk, t), c, vals in zip(sources, cleaned, got["items"]):
        d = decide(vals, c["letters"], c["script"], got["threads"].get(tk) if tk is not None else None,
                   html=c["html"], damaged=c["damaged"], heard=(heard or {}).get(k))
        d.update(source_type=st, source_key=k, extraction_id=e, sha256=TR.sha256_text(t), letters=c["letters"],
                 html=c["html"], chars=len(t or ""), detector_version=got.get("detector_version"))
        out.append(d)
    return out


def _save(conn, case_id, decisions):
    for d in decisions:
        conn.execute(text(
            "INSERT INTO phone_text_languages (id, case_id, extraction_id, source_type, source_key, source_sha256, "
            "outcome, language, language_name, confidence, decided_over, letters, detector, detector_version, "
            "rule_version) VALUES (:i, CAST(:c AS uuid), :e, :st, CAST(:k AS uuid), :sha, :o, :l, :ln, :cf, :ov, :lt, "
            ":dt, :dv, :rv) ON CONFLICT (case_id, source_type, source_key) DO UPDATE SET source_sha256 = "
            "EXCLUDED.source_sha256, outcome = EXCLUDED.outcome, language = EXCLUDED.language, language_name = "
            "EXCLUDED.language_name, confidence = EXCLUDED.confidence, decided_over = EXCLUDED.decided_over, letters = "
            "EXCLUDED.letters, detector = EXCLUDED.detector, detector_version = EXCLUDED.detector_version, "
            "rule_version = EXCLUDED.rule_version, created_at = now()"),
            {"i": uuid.uuid4(), "c": case_id, "e": d["extraction_id"], "st": d["source_type"], "k": str(d["source_key"]),
             "sha": d["sha256"], "o": d["outcome"], "l": d["language"], "ln": d["language_name"],
             "cf": d["confidence"], "ov": d["decided_over"], "lt": d["letters"], "dt": DETECTOR,
             "dv": d["detector_version"], "rv": RULE_VERSION})


def auto_translatable(d) -> bool:
    return (d["outcome"] == "other" and d["language"] in M.PAIRS and M.installed(d["language"]) and not d["html"]
            and d["chars"] <= AUTO_TRANSLATE_MAX_CHARS)


def _queue_translations(conn, case_id, decisions) -> int:
    from services.phone import translation_fix
    if translation_fix.mode(conn, case_id) == "asked":
        # the case translates only when someone asks (pd-trans F): languages are still identified, nothing is queued
        return 0
    n = 0
    for d in decisions:
        if not auto_translatable(d):
            continue
        done = TR._current_done(conn, case_id, d["source_type"], d["source_key"])
        if done is not None and done.source_sha256 == d["sha256"] and done.outcome == "translated":
            continue
        n += conn.execute(text(
            "INSERT INTO phone_translations (id, case_id, extraction_id, source_type, source_key, target_language, "
            "automatic, language_given, decided_over) VALUES (:i, CAST(:c AS uuid), :e, :t, CAST(:k AS uuid), :tl, true, "
            ":lg, :ov) ON CONFLICT (case_id, source_type, source_key) WHERE state IN ('queued', 'running') DO NOTHING"),
            {"i": uuid.uuid4(), "c": case_id, "e": d["extraction_id"], "t": d["source_type"], "k": str(d["source_key"]),
             "tl": TR.TARGET, "lg": d["language"], "ov": d["decided_over"]}).rowcount
    return n


def identify_case_step(engine, case_id) -> int:
    """Identify the next conversations (and machine texts) of one case; returns the number of texts identified."""
    with engine.connect() as c:
        derived = _derived(c, case_id, 200)
        threads = [] if derived else _unidentified_threads(c, case_id, THREADS_PER_STEP)
        rows = _messages(c, case_id, threads) if threads else []
    sources = [("derived_text", r.id, r.extraction_id, None, r.body) for r in derived]
    sources += [("message", r.event_uid, r.extraction_id, r.thread_key, r.body) for r in rows
                if not r.identified][:MESSAGES_PER_STEP]
    if not sources:
        return 0
    decisions = identify(sources, [(r.thread_key, r.body) for r in rows if r.identified],
                         heard={r.id: r.heard for r in derived if r.heard})
    with engine.begin() as c:
        _save(c, case_id, decisions)
        queued = _queue_translations(c, case_id, decisions)
    log.info("languages: %d texts of case %s identified, %d translations queued", len(decisions), case_id, queued)
    return len(decisions)


def step(engine, force=False) -> int:
    from services.phone import media_auto
    now = time.monotonic()
    if not force and now - _last["at"] < STEP_SECONDS:
        return 0
    _last["at"] = now
    if not media_auto.enabled() or media_auto.held():
        return 0
    with engine.connect() as c:
        order = media_auto.case_order(c)
    for case_id in order:
        n = identify_case_step(engine, case_id)
        if n:
            return n
    return 0


# ---- what the screen shows ----------------------------------------------------------------------------------------

def summary(conn, case_id) -> dict:
    """True counts for one case: texts identified, by outcome; languages other than English with their counts, how
    many are translated, waiting, or have no model on this server; texts not yet identified."""
    rows = conn.execute(text(
        "SELECT l.outcome, l.language, max(l.language_name) AS name, count(*) AS n, "
        "count(*) FILTER (WHERE EXISTS (SELECT 1 FROM phone_translations t WHERE t.case_id = l.case_id AND "
        "t.source_type = l.source_type AND t.source_key = l.source_key AND t.state = 'done' AND t.outcome = "
        "'translated' AND t.source_sha256 = l.source_sha256)) AS translated, "
        "count(*) FILTER (WHERE EXISTS (SELECT 1 FROM phone_translations t WHERE t.case_id = l.case_id AND "
        "t.source_type = l.source_type AND t.source_key = l.source_key AND t.state IN ('queued', 'running'))) AS waiting "
        "FROM phone_text_languages l WHERE l.case_id = CAST(:c AS uuid) GROUP BY 1, 2 ORDER BY 4 DESC"),
        {"c": str(case_id)}).fetchall()
    from services.phone import media_auto
    messages = int(conn.execute(text(
        "SELECT count(*) FROM pv_comm_event WHERE case_id = CAST(:c AS uuid) AND length(btrim(coalesce(body, ''))) > 0"),
        {"c": str(case_id)}).scalar() or 0)
    by = {"english": 0, "other": 0, "unsure": 0, "too_short": 0, "web_page": 0, "damaged": 0}
    langs = []
    for r in rows:
        by[r.outcome] = by.get(r.outcome, 0) + int(r.n)
        if r.outcome == "other":
            has = r.language in M.PAIRS and M.installed(r.language)
            langs.append({"language": r.language, "name": r.name, "items": int(r.n), "translated": int(r.translated),
                          "waiting": int(r.waiting), "model_installed": has,
                          "how": SCRIPTS[r.language][2] if r.language in SCRIPTS else None,
                          "words": None if has else "%s %s in %s: no translation model on this server" % (
                              "{:,}".format(int(r.n)), "text" if int(r.n) == 1 else "texts", r.name)})
    identified = sum(by.values())
    return {"identified": identified, "messages_with_text": messages, "by_outcome": by, "languages": langs,
            "automatic": media_auto.enabled()}
