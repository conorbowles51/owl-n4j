"""Stages 2b and 3b: near copies, hits from the brief, the order of the queue, and where each file goes."""
from __future__ import annotations

import collections
import datetime as dt
import hashlib
import json
import re
import unicodedata
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import db
from .filetypes import content_class

NEAR = 4                       # differing bits, of 64, under which two pictures count as near copies
WINDOW_SLACK = dt.timedelta(hours=12)


# --- the brief ------------------------------------------------------------------------------------------------------

_PHONE = re.compile(r"(?<![\w.])\+?\d[\d ()./-]{6,17}\d(?!\w)")
_AMOUNT = re.compile(r"(?:[€$£]\s?|\b(?:EUR|USD|GBP)\s?)(\d{1,3}(?:[,. ]\d{3})*(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)(?!\d)")
_NAMES = re.compile(r"(?<=[\w,;:'’)] )(?:[A-Z][\w'’-]+)(?: (?:[A-Z][\w'’-]+))*")
_STOP = {"I", "The", "He", "She", "They", "It", "On", "In", "At", "A", "An", "His", "Her", "Their", "And", "But", "January", "February",
         "March", "April", "May", "June", "July", "August", "September", "October", "November", "December", "Monday", "Tuesday",
         "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}
KINDS = {"people": "name", "places": "place", "phones": "phone", "plates": "plate", "amounts": "amount", "words": "word"}


def load_brief(path: str) -> dict:
    raw = Path(path).read_bytes()
    data = yaml.safe_load(raw.decode("utf-8"))
    if not isinstance(data, dict) or not str(data.get("text") or "").strip():
        raise SystemExit("The brief needs a 'text' with one paragraph.")
    unknown = set(data) - {"text", "timezone", "window", *KINDS}
    if unknown:
        raise SystemExit(f"The brief has lines this tool does not know: {', '.join(sorted(map(str, unknown)))}.")
    text = " ".join(str(data["text"]).split())
    zone = data.get("timezone") or "UTC"
    ZoneInfo(zone)
    terms, seen = [], set()

    def add(term, kind, auto):
        term = str(term).strip()
        key = (fold(term), kind)
        if term and key not in seen:
            seen.add(key)
            terms.append({"term": term, "kind": kind, "auto": auto})

    for field, kind in KINDS.items():
        for t in data.get(field) or []:
            add(t, kind, False)
    for m in _PHONE.finditer(text):
        if 7 <= len(re.sub(r"\D", "", m.group())) <= 15 and not re.match(r"\d{4}-\d\d-\d\d", m.group()):
            add(m.group(), "phone", True)
    for m in _AMOUNT.finditer(text):
        add(m.group(), "amount", True)
    given = " ".join(t for t, _ in seen)
    for m in _NAMES.finditer(text):
        words = [w for w in re.sub(r"['’]s\b", "", m.group()).split() if w not in _STOP]
        if words and fold(" ".join(words)) not in given:
            add(" ".join(words), "word", True)
    window = None
    if data.get("window"):
        window = []
        for side in ("from", "to"):
            v = data["window"][side]
            v = v if isinstance(v, dt.datetime) else dt.datetime.fromisoformat(str(v))
            window.append(v if v.tzinfo else v.replace(tzinfo=ZoneInfo(zone)))
        if window[0] >= window[1]:
            raise SystemExit("The brief's window ends before it starts.")
        window = [w.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for w in window]
    return {"brief_id": hashlib.sha256(raw).hexdigest()[:12], "sha256": hashlib.sha256(raw).hexdigest(), "text": text,
            "timezone": zone, "window": window, "terms": terms}


# --- near copies ----------------------------------------------------------------------------------------------------

def _phash(job):
    sha, path = job
    import imagehash
    from PIL import Image
    import pillow_heif
    pillow_heif.register_heif_opener()
    Image.MAX_IMAGE_PIXELS = 400_000_000
    try:
        with Image.open(path) as im:
            size = im.size
            im.draft("RGB", (256, 256))
            small = im.convert("RGB")
            small.thumbnail((256, 256))
            lo, hi = small.convert("L").getextrema()
            return sha, (int(str(imagehash.phash(small)), 16) if hi - lo > 12 else None), size, None
    except Exception as e:                     # a damaged picture stays in the queue with its reason
        return sha, None, None, f"The picture could not be opened: {type(e).__name__}: {e}"[:300]


def numbers(text: str) -> set[str]:
    """The dates, times, amounts and other numbers printed in a picture."""
    return {w for w in (re.sub(r"^\W+|\W+$", "", t) for t in text.split()) if sum(c.isdigit() for c in w) >= 2}


def same_numbers(a: set[str], b: set[str]) -> bool:
    """Two receipts or forms of one layout look the same; their numbers tell them apart. Few numbers decide nothing."""
    either = a | b
    return len(either) < 3 or len(a & b) >= 0.6 * len(either)


def near_copies(con, run: Path, workers: int) -> dict:
    rows = con.execute("""SELECT record_id, sha256, size, taken_at, path FROM record WHERE disposition = 'read'
                          AND true_type LIKE 'image/%' ORDER BY size DESC, path, record_id""").fetchall()
    con.execute("UPDATE record SET near_group = NULL, near_of = NULL")
    jobs = [(r["sha256"], str(run / "store" / r["sha256"][:2] / r["sha256"])) for r in rows]
    hashes, counts, printed = {}, collections.Counter(), {}

    def read_in(sha):
        if sha not in printed:
            printed[sha] = numbers(" ".join(e[0] or "" for e in con.execute("SELECT text FROM extract WHERE sha256 = ?", (sha,))))
        return printed[sha]

    with ProcessPoolExecutor(workers) as pool:
        for (sha, value, size, err), r in zip(pool.map(_phash, jobs, chunksize=16), rows):
            hashes[r["record_id"]] = value
            if value is not None:
                db.update(con, r["record_id"], phash=f"{value:016x}")
            if size:
                db.update(con, r["record_id"], width=size[0], height=size[1])
            if err:
                db.update(con, r["record_id"], error=err)
                counts["unreadable"] += 1
    # Two hashes within 4 bits share at least one of 5 slices, so only pictures sharing a slice are compared.
    cuts = [(0, 13), (13, 26), (26, 39), (39, 52), (52, 64)]
    shelves = [collections.defaultdict(list) for _ in cuts]
    for r in rows:                             # largest file first, so the best copy stands for its group
        h = hashes[r["record_id"]]
        if h is None:
            continue
        keys = [(h >> a) & ((1 << (b - a)) - 1) for a, b in cuts]
        best, unlike = None, False
        for shelf, k in zip(shelves, keys):
            for other, oh, sha in shelf[k]:
                d = (h ^ oh).bit_count()
                if d <= NEAR and (best is None or d < best[0]):
                    if same_numbers(read_in(r["sha256"]), read_in(sha)):
                        best = (d, other)
                    else:
                        unlike = True
        counts["alike_with_other_numbers"] += unlike and not best
        if best:
            con.execute("UPDATE record SET near_group = ?, near_of = ? WHERE record_id = ?", (best[1], best[1], r["record_id"]))
            con.execute("UPDATE record SET near_group = ? WHERE record_id = ?", (best[1], best[1]))
            counts["near_copies"] += 1
        else:
            for shelf, k in zip(shelves, keys):
                shelf[k].append((r["record_id"], h, r["sha256"]))
    counts["fragments"] = fragments(con, run)
    con.commit()
    return dict(counts)


def fragments(con, run: Path) -> int:
    """A file found in unused space that is only the start of a listed file goes last, behind that file."""
    blob = lambda sha: run / "store" / sha[:2] / sha                                                  # noqa: E731
    carved = con.execute("""SELECT record_id, sha256, size FROM record WHERE kind = 'carved' AND disposition = 'read' AND near_of IS NULL
                            AND size >= 512 ORDER BY size DESC, record_id""").fetchall()
    heads, n = collections.defaultdict(list), 0
    if carved:
        for r in con.execute("""SELECT record_id, sha256, size FROM record WHERE disposition = 'read' AND kind <> 'carved' AND depth = 0
                                ORDER BY record_id"""):
            with open(blob(r["sha256"]), "rb") as f:
                heads[f.read(512)].append(r)
    for c in carved:
        with open(blob(c["sha256"]), "rb") as f:
            start = f.read(512)
        for r in heads.get(start, []):
            if r["size"] <= c["size"]:
                continue
            with open(blob(c["sha256"]), "rb") as a, open(blob(r["sha256"]), "rb") as b:
                same = all(x == b.read(len(x)) for x in iter(lambda: a.read(1 << 20), b""))
            if same:
                con.execute("UPDATE record SET near_group = ?, near_of = ? WHERE record_id = ?", (r["record_id"], r["record_id"], c["record_id"]))
                n += 1
                break
    return n


# --- hits -----------------------------------------------------------------------------------------------------------

def fold(text: str) -> str:
    """Lower case without accents, one character for one, so a position in the result is a position in the text."""
    return "".join((unicodedata.normalize("NFKD", c)[:1] or c).lower()[:1] or c for c in text)


def _number(s: str) -> float | None:
    s = s.replace(" ", "")
    m = re.match(r"(.*?)(?:[.,](\d{2}))?$", s)
    whole = re.sub(r"[.,]", "", m.group(1))
    return float(f"{whole}.{m.group(2) or '00'}") if whole.isdigit() else None


class Finder:
    def __init__(self, terms: list[dict]):
        self.words, self.phones, self.amounts = [], {}, {}
        for t in terms:
            if t["kind"] == "phone":
                digits = re.sub(r"\D", "", t["term"])
                if len(digits) >= 7:
                    self.phones[digits[-9:].lstrip("0")] = t
            elif t["kind"] == "amount":
                m = re.search(r"\d[\d., ]*", t["term"])
                value = _number(m.group().rstrip("., ")) if m else None
                if value is not None:
                    self.amounts[value] = t
            elif t["kind"] == "plate":
                chars = re.sub(r"[\W_]", "", fold(t["term"]))
                if chars:
                    self.words.append((t, re.compile(r"(?<!\w)" + r"[\s\-·.]{0,2}".join(map(re.escape, chars)) + r"(?!\w)")))
            else:
                parts = fold(t["term"]).split()
                if parts:
                    self.words.append((t, re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, parts)) + r"(?!\w)")))

    def find(self, text: str):
        """(term, count, position, length) for each term found."""
        low = fold(text)
        for t, pattern in self.words:
            found = list(pattern.finditer(low))
            if found:
                yield t, len(found), found[0].start(), found[0].end() - found[0].start()
        for wanted, pattern, key in ((self.phones, _PHONE, lambda m: re.sub(r"\D", "", m.group())[-9:].lstrip("0")),
                                     (self.amounts, re.compile(r"(?<![\d.,])\d{1,3}(?:[,. ]\d{3})*(?:[.,]\d{2})?(?!\d)|(?<![\d.,])\d+(?:[.,]\d{2})?(?!\d)"),
                                      lambda m: _number(m.group()))):
            if not wanted:
                continue
            got = collections.defaultdict(list)
            for m in pattern.finditer(text):
                k = key(m)
                if k in wanted:
                    got[k].append(m)
            for k, ms in got.items():
                yield wanted[k], len(ms), ms[0].start(), len(ms[0].group())


def find_hits(con, brief: dict) -> dict:
    con.execute("DELETE FROM hit")
    finder, n = Finder(brief["terms"]), collections.Counter()

    def save(rid, text, where):
        for t, count, at, length in finder.find(text):
            a, b = max(0, at - 80), min(len(text), at + length + 80)
            db.put(con, "hit", {"record_id": rid, "term": t["term"], "kind": t["kind"], "count": count, "offset": at,
                                "sample": text[a:b], "where_found": where}, replace=True)
            n[where] += 1

    for r in con.execute("SELECT record_id, path, alias, sha256, disposition FROM record WHERE disposition NOT IN ('known', 'duplicate')").fetchall():
        save(r["record_id"], r["path"] + ("\n" + r["alias"] if r["alias"] else ""), "path")
        if r["sha256"] and r["disposition"] == "read":
            for e in con.execute("SELECT kind, text FROM extract WHERE sha256 = ?", (r["sha256"],)).fetchall():
                if e["text"]:
                    save(r["record_id"], e["text"], e["kind"])
    con.commit()
    return dict(n)


# --- order and route ------------------------------------------------------------------------------------------------

ROUTE = {"image": "image", "audio": "audio", "video": "video", "mail": "mail", "chat": "chat"}


def _dates(con, r) -> tuple[list[str], bool]:
    """Every time a record may carry, and whether any comes from the content itself."""
    inner = [r["taken_at"], r["internal_at"]]
    printed = json.loads(r["times"] or "{}")
    inner += [printed.get("gps_utc"), printed.get("last")]
    inner = [t for t in inner if t]
    disk = [t for t in (r["crtime"], r["mtime"]) if t]
    return inner + disk, bool(inner)


def finish(con, brief: dict) -> dict:
    """Give every record still marked ``read`` its place in the queue, or the reason it is not in it."""
    window = None
    if brief["window"]:
        lo, hi = (dt.datetime.strptime(w, "%Y-%m-%dT%H:%M:%SZ") for w in brief["window"])
        window = [(t).strftime("%Y-%m-%dT%H:%M:%SZ") for t in (lo - WINDOW_SLACK, hi + WINDOW_SLACK)]
    hits = collections.defaultdict(list)
    for h in con.execute("SELECT record_id, term FROM hit ORDER BY term"):
        if h["term"] not in hits[h["record_id"]]:
            hits[h["record_id"]].append(h["term"])
    # A name on everything (the drive owner's own, in every mail) does not help to choose what is read first.
    queue = con.execute("SELECT count(*) FROM record WHERE disposition = 'read'").fetchone()[0]
    found_in = collections.Counter(t for terms in hits.values() for t in terms)
    everywhere = {t for t, n in found_in.items() if n > max(50, queue * 0.05)}
    counts, copies = collections.Counter(), []
    for r in con.execute("SELECT * FROM record WHERE disposition = 'read'").fetchall():
        rid, cls = r["record_id"], content_class(r["true_type"])
        if r["encrypted"]:
            db.update(con, rid, disposition="flagged", reason_code="encrypted", reason="Locked with a password. It needs the password to open.")
            counts["flagged"] += 1
            continue
        if cls in ("unknown", "archive", "pst", "mailbox"):
            why = "Its content matches no type this tool knows."
            if r["deleted"]:
                why += " It was deleted, so other data may have overwritten it."
            elif cls != "unknown":
                why = "It could not be opened."
            db.update(con, rid, disposition="flagged", reason_code="unknown_type" if cls == "unknown" else "damaged", reason=why)
            counts["flagged"] += 1
            continue
        route = ROUTE.get(cls, "document")
        if r["kind"] in ("conversation", "calls"):
            route = "chat"
        elif r["kind"] == "browsing":
            route = "browsing"
        elif r["route"] == "scan":
            route = "scan"
        if route in ("document", "scan", "image"):
            text = " ".join(e["text"] or "" for e in con.execute("SELECT text FROM extract WHERE sha256 = ?", (r["sha256"],)))
            letters = sum(c.isalnum() for c in text)
            if route == "image" and letters >= 600 and (r["height"] or 0) > (r["width"] or 1) * 0.6:
                route = "scan"
            if route == "document" and not letters:
                err = con.execute("SELECT error FROM extract WHERE sha256 = ? AND error IS NOT NULL", (r["sha256"],)).fetchone()
                db.update(con, rid, disposition="flagged", reason_code="no_text", error=r["error"] or (err[0] if err else None),
                          reason="A document with no readable text.")
                counts["flagged"] += 1
                continue
        dates, inner = _dates(con, r)
        inside = window and any(window[0] <= t <= window[1] for t in dates)
        named = [t for t in hits.get(rid, []) if t not in everywhere]
        if inside and named:
            priority, why = 0, f"Dated in the brief's window and mentions {', '.join(named[:4])}."
        elif inside or named:
            priority, why = 5, "Dated in the brief's window." if inside else f"Mentions {', '.join(named[:4])}."
        elif r["kind"] == "found_text":
            priority, why = 25, "A list of addresses and numbers, kept lower."
        elif cls == "image" and (min(r["width"] or 999, r["height"] or 999) < 100 or (r["size"] or 0) < 3000):
            priority, why = 25, "A small picture or icon, kept lower."
        elif cls in ("code", "db", "lnk"):
            priority, why = 25, "Program text, an app's database or a shortcut, kept lower."
        elif window and dates and not inside:
            priority, why = 20, "Outside the brief's date window, kept lower."
        else:
            priority, why = 10, "No date window to compare it with." if not window else "It carries no date."
        if r["near_of"]:
            copies.append((rid, r["near_of"], priority, r["kind"] == "carved" and cls != "image"))
        db.update(con, rid, disposition="queued", reason_code="queued", reason="Goes to a model.", priority=priority,
                  priority_reason=why, route=route)
        counts[route] += 1
    for rid, other, own, start in copies:       # a copy goes last only behind a file that stands at least as high as the copy would
        twin = con.execute("SELECT path, disposition, priority FROM record WHERE record_id = ?", (other,)).fetchone()
        if twin["disposition"] == "queued" and twin["priority"] <= own:
            db.update(con, rid, priority=30, priority_reason=f"{'The start' if start else 'Near copy'} of {twin['path']}, which is read first.")
    con.commit()
    return dict(counts)


def reorder(con) -> None:
    """Put a queue back to ``read`` so a new brief can order it again. Nothing is read from the image twice."""
    con.execute("""UPDATE record SET disposition = 'read', reason = NULL, reason_code = NULL, priority = NULL, priority_reason = NULL,
                   route = CASE WHEN route = 'scan' AND true_type = 'application/pdf' THEN 'scan' END
                   WHERE disposition = 'queued' OR (disposition = 'flagged' AND reason_code IN ('unknown_type', 'no_text'))""")
    con.commit()


def accounting(con) -> dict:
    """Counts per reason. Raises when they do not add up to the number of records, or a record has no reason."""
    total = con.execute("SELECT count(*) FROM record").fetchone()[0]
    rows = [dict(r) for r in con.execute("""SELECT disposition, reason_code, count(*) n, coalesce(sum(size), 0) bytes FROM record
                                            GROUP BY disposition, reason_code ORDER BY n DESC""")]
    loose = [r for r in rows if r["disposition"] in (None, "pending", "read") or not r["reason_code"]]
    if loose or sum(r["n"] for r in rows) != total:
        raise SystemExit(f"The counts do not add up: {total} records, {loose} without a reason.")
    orphans = con.execute("""SELECT count(*) FROM record d LEFT JOIN record f ON f.record_id = d.duplicate_of
                             WHERE d.disposition = 'duplicate' AND (f.record_id IS NULL OR f.disposition = 'duplicate')""").fetchone()[0]
    if orphans:
        raise SystemExit(f"{orphans} copies point at no file that goes forward.")
    kinds = {r[0]: r[1] for r in con.execute("SELECT kind, count(*) FROM record GROUP BY kind")}
    return {"total": total, "reasons": rows, "kinds": kinds}
