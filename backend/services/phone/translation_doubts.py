"""Which words of a machine translation the model was unsure of (pd-trans, 3 Dec 2026).

The translation model (OPUS-MT, MarianMT) gives a probability for every word piece it writes. After a translation is
made, its English is read back through the same model beside its original ("forced decoding": the model is shown
the original and the English it wrote, and says how likely it found each piece). A word's probability is the lowest
of its pieces. The model's attention from that English word back to the original names the original word it came
from most, so a doubtful line can say which Spanish word the machine was unsure of ("taller").

Kept per translation: ``doubts`` (each English word under ``KEEP_BELOW``, with its probability and the original
word it was drawn from most), ``doubt_min`` (the lowest word probability of the line) and ``doubt_scorer`` (this
method and its version). A line is shown as "Machine, unsure" when ``doubt_min`` is under ``UNSURE_BELOW``.

The threshold was measured, not guessed: see ``UNSURE_BELOW``. Changing it needs no new scoring, because every word
under ``KEEP_BELOW`` is kept.

The work runs like translation itself: in a child process that refuses every outbound connection (``derive.GUARD``),
offline, with a memory cap and a time limit, at the lowest priority of the phone worker's turns (only when no
reading or translation is waiting).
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys

from sqlalchemy import text

from services.phone import derive
from services.phone import translate_models as M

log = logging.getLogger(__name__)

SCORER = ("forced decoding with the translation model, r3 (copied and near-copied words, web names, non-words and "
          "function words left out)")
# Pieces read back per model pass, padded to the longest. Measured 4 Dec 2026 on 40 lines (64 pieces) of Phone
# reference 1 at load about 60: one at a time 74.2 s, 8 at a time 46.4 s, 16 at a time 27.0 s, with the same doubts and
# the same unsure lines (lowest word probability within 0.0001).
PASS_SIZE = 16
# Words kept per line, so the line threshold can move without scoring again.
KEEP_BELOW = 0.5
# A line is "Machine, unsure" when one of its words scored under this. Measured 4 Dec 2026 with this scorer on 200
# Spanish lines of Phone reference 1 (PD-TRANS-STATUS.md, "How unsure lines are decided"): under 0.1, 17 lines
# (8.5%), most of them real slips ("yegar" as "leave", "iglecia" as "magic", "morras" as "bollocks"); under 0.2, 39
# lines (19.5%), with many sound translations among them ("Dale" as "Come on", "apuestan" as "bet").
UNSURE_BELOW = 0.1
BATCH = 200
TIMEOUT = 1800

# The scoring, as source text run inside both children: this one (scoring translations made before) and the
# translation child (scoring each translation as it is made, with the model already loaded).
#
# What is not a doubt (measured 3 Dec 2026 on 400 Spanish lines of Phone reference 1: with no filter, 40% of lines had
# a word under 0.2, and the lowest were links, @handles, emoji the model cannot read, and names copied through):
# - a word the model copied from the original (a name, a handle, a link, a cognate spelled the same);
# - a word that is not mostly letters (links, handles, numbers, emoji leftovers);
# - a small function word ("the", "of", "so", "yes"), whose low chance is the model choosing between phrasings.
# - a web name (a word with a dot inside, "isabellaramirez.tv") or a near-copy of an original word, one or two letters
#   off in any case ("Isabellaramirez.tv" for "isabelaramirez.tv", "ŠAyúdanos" for "Ayúdanos"): measured 4 Dec 2026 on
#   Phone reference 1, the respelled handle was the top word to check (7 lines). The same test runs on lines scored
#   before (``copied``), so they stop showing such words without scoring again.
COPY_FN = r'''
import difflib


def _plain(w):
    return w.strip(".,;:!?\u00bf\u00a1\"'()[]*_-\u2019\u201c\u201d").lower()


def _copied(en, originals):
    """Whether an English word (already plain) is a web name or within one or two letters of an original word."""
    if "." in en:
        return True
    return any(o and difflib.SequenceMatcher(None, en, o.lower()).ratio() >= 0.85 for o in originals)
'''
exec(COPY_FN)

SCORE_FN = COPY_FN + r'''
SKIP_WORDS = {"a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "from", "with", "and", "or", "but", "so",
              "if", "as", "is", "are", "was", "be", "it", "its", "it's", "that", "that's", "this", "there", "here",
              "i", "i'm", "you", "he", "she", "we", "they", "me", "him", "her", "us", "them", "my", "your", "his",
              "our", "their", "yes", "no", "not", "ok", "okay", "oh", "well", "do", "does", "did", "have", "has",
              "will", "would", "can", "what", "how", "who", "when", "where", "why", "all", "just", "very", "too"}


def _words(toks):
    out = []
    for i, t in enumerate(toks):
        if t in ("</s>", "<pad>", "<unk>"):
            continue
        if t.startswith("\u2581") or not out:
            out.append([t.lstrip("\u2581"), [i]])
        else:
            out[-1][0] += t
            out[-1][1].append(i)
    return [(w, ix) for w, ix in out if w]


def _counts(w):
    letters = sum(1 for ch in w if ch.isalpha())
    return letters >= 2 and letters >= 0.8 * len(w) and not any(c in w for c in "@/#<>")


def score_pairs(tok, model, torch, pairs, keep_below):
    """(lowest word probability, [doubtful words]) for one translation's (original, English) pieces."""
    got = score_items(tok, model, torch, [{"id": "one", "pairs": pairs}], keep_below)["one"]
    return got["min"], got["words"]


def _row(tok, torch, src, lab, probs, att, keep_below, ids):
    low, found = None, []
    p = probs[torch.arange(len(lab)), lab].tolist()
    sw = [(w, ix) for w, ix in _words(tok.convert_ids_to_tokens(ids)) if _counts(_plain(w))]
    source = src.lower()
    originals = [_plain(o) for o in source.split()]
    for w, ix in _words(tok.convert_ids_to_tokens(lab)):
        en = _plain(w)
        if not _counts(en) or en in SKIP_WORDS or en in source or _copied(en, originals):
            continue
        wp = min(p[i] for i in ix)
        low = wp if low is None else min(low, wp)
        if wp < keep_below:
            a = att[ix].sum(0)
            es = _plain(max(sw, key=lambda s: float(a[s[1]].sum()))[0]) if sw else ""
            found.append({"en": w.strip(".,;:!?¿¡\"'()"), "es": es, "p": round(wp, 4)})
    return low, found


def score_items(tok, model, torch, items, keep_below, size=16):
    """{id: {"min", "words"}} for many translations, their pieces read back in padded batches of ``size``."""
    flat = [(item["id"], s, t) for item in items for s, t in item["pairs"]]
    acc = {item["id"]: [None, []] for item in items}
    for b in range(0, len(flat), size):
        chunk = flat[b:b + size]
        enc = tok([c[1] for c in chunk], text_target=[c[2] for c in chunk], return_tensors="pt", truncation=True,
                  max_length=512, padding=True)
        o = model(input_ids=enc["input_ids"], attention_mask=enc["attention_mask"], labels=enc["labels"],
                  output_attentions=True)
        probs = torch.softmax(o.logits, -1)
        pad = tok.pad_token_id
        for k, (iid, src, _) in enumerate(chunk):
            n_t = int((enc["labels"][k] != pad).sum())
            n_s = int(enc["attention_mask"][k].sum())
            lab = enc["labels"][k][:n_t]
            att = o.cross_attentions[-1][k].mean(0)[:n_t, :n_s]
            low, found = _row(tok, torch, src, lab, probs[k][:n_t], att, keep_below, enc["input_ids"][k][:n_s])
            a = acc[iid]
            if low is not None:
                a[0] = low if a[0] is None else min(a[0], low)
            a[1] += found
    return {i: {"min": (round(v[0], 4) if v[0] is not None else None), "words": v[1]} for i, v in acc.items()}
'''

_CHILD = derive.GUARD + r'''
import json, os, resource, sys
mb = int(os.environ.get("LOUPE_PHONE_DERIVE_MEMORY_MB", "6144"))
resource.setrlimit(resource.RLIMIT_AS, (mb * 1024 * 1024, mb * 1024 * 1024))
req = json.load(sys.stdin)
import torch
torch.set_num_threads(int(os.environ.get("OMP_NUM_THREADS", "2")))
from transformers import MarianMTModel, MarianTokenizer
from transformers.utils import logging as hf_logging
hf_logging.set_verbosity_error()
tok = MarianTokenizer.from_pretrained(req["model_dir"], local_files_only=True)
model = MarianMTModel.from_pretrained(req["model_dir"], local_files_only=True, attn_implementation="eager")
model.eval()
''' + SCORE_FN + r'''
with torch.inference_mode():
    answers = score_items(tok, model, torch, req["items"], req["keep_below"], req.get("size", 16))
print(json.dumps({"answers": answers}))
'''


def pairs_of(segments) -> list:
    """(original, English) per piece the model translated, as stored with the translation."""
    return [[s["source"], s["text"]] for s in (segments or [])
            if isinstance(s, dict) and (s.get("source") or "").strip() and (s.get("text") or "").strip()]


def run_child(model_dir: str, items: list, timeout: int = TIMEOUT) -> dict:
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LOUPE_PHONE_DERIVE_MEMORY_MB")}
    env.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1",
                "HF_HUB_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "2", "TOKENIZERS_PARALLELISM": "false"})
    payload = json.dumps({"model_dir": model_dir, "items": items, "keep_below": KEEP_BELOW, "size": PASS_SIZE})
    r = subprocess.run([sys.executable, "-I", "-c", _CHILD], input=payload, capture_output=True, text=True,
                       timeout=timeout, env=env)
    if r.returncode != 0:
        raise RuntimeError(((r.stderr or "").strip().splitlines() or ["scoring child failed"])[-1][:300])
    return json.loads(r.stdout.strip().splitlines()[-1])["answers"]


def _waiting(conn, limit):
    """Finished translations not scored yet, for one language with a model on this server, check cases first."""
    from services.phone import media_auto
    langs = [iso for iso in M.PAIRS if M.installed(iso)]
    if not langs:
        return None, []
    for case_id in media_auto.case_order(conn):
        rows = conn.execute(text(
            "SELECT id, detected_language, segments FROM phone_translations WHERE case_id = CAST(:c AS uuid) AND "
            "state = 'done' AND outcome = 'translated' AND doubt_scorer IS NULL AND detected_language = ANY(:l) "
            "ORDER BY finished_at DESC, id LIMIT :n"), {"c": case_id, "l": langs, "n": limit}).fetchall()
        if rows:
            iso = rows[0].detected_language
            return iso, [r for r in rows if r.detected_language == iso]
    return None, []


def save(conn, answers: dict, ids: list) -> int:
    n = 0
    for i in ids:
        a = answers.get(str(i))
        if a is None:
            # nothing the model could read back (no pieces kept): scored, with no doubt
            a = {"min": None, "words": []}
        n += conn.execute(text(
            "UPDATE phone_translations SET doubts = CAST(:d AS jsonb), doubt_min = :m, doubt_scorer = :s WHERE id = :i "
            "AND doubt_scorer IS NULL"), {"d": json.dumps(a["words"]), "m": a["min"], "s": SCORER, "i": i}).rowcount
    return n


def run_pending(engine, limit=BATCH) -> list:
    """Score the next draw of unscored translations in one child. Returns the ids scored (empty: nothing waited)."""
    with engine.connect() as c:
        iso, rows = _waiting(c, limit)
    if not rows:
        return []
    items = [{"id": str(r.id), "pairs": pairs_of(r.segments)} for r in rows]
    items = [i for i in items if i["pairs"]]
    try:
        answers = run_child(str(M.model_dir(iso)), items) if items else {}
    except Exception as e:  # noqa: BLE001
        log.warning("translation doubt scoring failed: %s", e)
        return []
    with engine.begin() as c:
        save(c, answers, [r.id for r in rows])
    return [str(r.id) for r in rows]


def copied(d: dict) -> bool:
    """Whether a kept doubt is a web name or a near-copy of its original word: never a word to check, also on lines
    scored before r3."""
    en = _plain(d.get("en") or "")
    return bool(en) and _copied(en, [_plain(d.get("es") or "")])


def unsure(t: dict) -> bool:
    """Whether a translation is shown as "Machine, unsure": a word under the threshold that is not a copy."""
    m = t.get("doubt_min")
    if m is None or float(m) >= UNSURE_BELOW:
        return False
    return "doubts" not in t or bool(doubt_words(t))


def effective_min(doubts) -> float | None:
    """The lowest probability among a line's doubts that are not copies (``None`` when every one is)."""
    ps = [float(d.get("p", 1)) for d in (doubts or []) if not copied(d)]
    return min(ps) if ps else None


def doubt_words(t: dict) -> list:
    """The original words the machine was unsure of in one line, most doubtful first, each once."""
    seen, out = set(), []
    for d in sorted(t.get("doubts") or [], key=lambda d: d.get("p", 1)):
        if d.get("p", 1) >= UNSURE_BELOW or copied(d):
            continue
        key = (d.get("es") or "").lower()
        if key and key not in seen:
            seen.add(key)
            out.append({"es": d.get("es"), "en": d.get("en"), "p": d.get("p")})
    return out
