"""Stage 5: one queue, ordered by how much a person should look at each file, in three groups of equal weight.

Two things decide the order. Meaning search compares every file with the brief and never misses a file for want of a
keyword. The judge then reads each file against the brief and gives a group, a score, a reason and the words it rests
on. A quote is kept only when those words are in the file. Files the judge calls unrelated stay in the queue, last.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from loupe_triage import db

from . import RANK_VERSION, prompts
from .client import ModelError, ServerDown
from .config import Config
from .read import Reader, extracted, now, said, too_small

GROUPS = ("fits", "against", "outside")
EMBED_CHARS, EMBED_OVERLAP = 1500, 150
# Share of the final score: the judge, the meaning search, and plain facts (dated in the window, words of the brief).
WEIGHTS = {"judge": 0.7, "meaning": 0.2, "facts": 0.1}
VECTORS = """CREATE TABLE IF NOT EXISTS vector (text_hash TEXT, model_digest TEXT, vec BLOB,
             PRIMARY KEY (text_hash, model_digest))"""


def cut(text: str, size: int, overlap: int) -> list[tuple[int, str]]:
    """(offset, part). Breaks at a line or a space where it can."""
    parts, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            at = max(text.rfind("\n", start + size // 2, end), text.rfind(" ", start + size * 3 // 4, end))
            end = at if at > start else end
        if text[start:end].strip():
            parts.append((start, text[start:end]))
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return parts


def find_quote(quote: str, source: str) -> str | None:
    """The quote as it stands in the source, or None. Spacing, case and quotation marks may differ; words may not."""
    words = re.findall(r"\w+", quote)
    if not words:
        return None
    found = re.search(r"\W+".join(re.escape(w) for w in words), source, re.I)
    return found.group(0) if found else None


def local(stamp: str | None, zone: ZoneInfo) -> str | None:
    if not stamp:
        return None
    when = dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return when.astimezone(zone).strftime("%A %-d %B %Y %H:%M")


class Material:
    """What the judge is given for one record: facts, the file's own words, and what models read in it."""

    def __init__(self, con, record, brief: dict):
        self.con, self.record, self.brief = con, record, brief
        self.zone = ZoneInfo(brief.get("timezone") or "UTC")
        self.readings = {}
        for row in con.execute("""SELECT * FROM reading WHERE sha256 = ? AND error IS NULL AND kind != 'judgement'
                                  ORDER BY finished""", (record["sha256"],)):
            self.readings[row["kind"]] = row
        own = extracted(con, record["sha256"])
        self.own = (own or {}).get("text") or ""
        self.frames = json.loads(self.readings["description"]["keyframes"] or "[]") if "description" in self.readings else []
        self.segments = json.loads(self.readings["transcript"]["segments"] or "[]") if "transcript" in self.readings else []
        self.times = self._times()

    def _times(self) -> list[tuple[str, str]]:
        r = self.record
        sent = self.con.execute("SELECT min(sent_at), max(sent_at) FROM entry WHERE record_id = ?", (r["record_id"],)).fetchone()
        out = []
        if sent[0]:
            out.append(("First message or visit", sent[0]))
            if sent[1] != sent[0]:
                out.append(("Last message or visit", sent[1]))
        if r["taken_at"]:
            out.append(("Taken", r["taken_at"]))
        if r["internal_at"]:
            out.append(("Made, by the file's own record", r["internal_at"]))
        if not out and r["mtime"]:
            out.append(("File date on the disk", r["mtime"]))
        return out

    def in_window(self) -> bool:
        window = self.brief.get("window")
        return bool(window and any(window[0] <= t <= window[1] for _, t in self.times))

    def hits(self) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT DISTINCT term FROM hit WHERE record_id = ? ORDER BY term",
                                               (self.record["record_id"],))]

    def facts(self) -> str:
        r, kinds = self.record, {"image": "picture", "scan": "scanned page", "audio": "sound recording", "video": "video",
                                 "mail": "email", "chat": "messages", "browsing": "web browsing history", "document": "document"}
        lines = [f"Kind: {kinds.get(r['route'], r['route'])}" + (", deleted" if r["deleted"] else ""), f"Name: {r['path'][-200:]}"]
        lines += [f"{label}: {local(t, self.zone)}" for label, t in self.times]
        if self.brief.get("window") and self.times:
            lines.append("Dated inside the time of the events." if self.in_window() else "Dated outside the time of the events.")
        if r["lat"] is not None and r["lon"] is not None:
            lines.append(f"Position: {r['lat']:.5f}, {r['lon']:.5f}")
        named = self.hits()
        if named:
            lines.append("Words of the brief found in it: " + ", ".join(named[:10]))
        return "\n".join(lines)

    def body(self) -> str:
        """The text that is judged and searched by meaning."""
        parts, read = [], self.readings
        if self.record["route"] in ("image", "video"):
            if "description" in read:
                head = "What a model saw in the picture" if self.record["route"] == "image" else "What a model saw in the video"
                parts.append(f"{head}:\n{read['description']['content']}")
                if self.record["route"] == "image":
                    words = json.loads(read["description"]["data"] or "{}").get("visible_text")
                    if words and not self.own:
                        parts.append(f"Words in the picture:\n{words}")
        if self.own:
            parts.append(("Words in the picture:\n" if self.record["route"] == "image" else "") + self.own)
        elif "image_text" in read:
            parts.append(read["image_text"]["content"])
        elif "document" in read and not {"description", "transcript"} & set(read):
            parts.append(read["document"]["content"])
        if "transcript" in read:
            words = said(read["transcript"])
            parts.append(f"What is said in it:\n{words}" if words else "No clear speech was found in the sound.")
        if "summary" in read and (self.record["route"] in ("audio", "video") or len(self.own) > 3000 or self._foreign()):
            parts.append(f"In short (by a model): {read['summary']['content']}")
        return "\n\n".join(parts)

    def _foreign(self) -> bool:
        own = self.con.execute("SELECT language FROM extract WHERE sha256 = ? AND language IS NOT NULL", (self.record["sha256"],)).fetchone()
        return bool(own and own[0] != "en")

    def evidence(self) -> str:
        """The file's own words only. A quote must come from here, never from a model's description."""
        read = self.readings
        seen = json.loads(read["description"]["data"] or "{}").get("visible_text") or "" if "description" in read else ""
        return "\n".join([self.own, read["image_text"]["content"] if "image_text" in read else "", seen,
                          *(f["visible_text"] for f in self.frames), *(s["text"] for s in self.segments)])

    def moment(self, *texts: str) -> int | None:
        """Where in a recording the judge's words point: the line it quotes, else the frame it describes best."""
        for text in filter(None, texts):
            for s in self.segments:
                if find_quote(text, s["text"]) or (len(s["text"]) > 12 and find_quote(s["text"], text)):
                    return s["start_ms"]
            for f in self.frames:
                if f["visible_text"] and find_quote(text, f["visible_text"]):
                    return f["ms"]
        for text in filter(None, texts):
            stamp = re.search(r"\b(?:(\d+):)?(\d{1,2}):(\d{2})\b", text)
            if stamp:
                ms = (int(stamp[1] or 0) * 3600 + int(stamp[2]) * 60 + int(stamp[3])) * 1000
                for x in [*(f["ms"] for f in self.frames), *(s["start_ms"] for s in self.segments)]:
                    if x // 1000 * 1000 == ms:
                        return x
        words = set(re.findall(r"\w{4,}", " ".join(filter(None, texts)).casefold()))
        best = max(self.frames, key=lambda f: len(words & set(re.findall(r"\w{4,}", f["description"].casefold()))), default=None)
        return best["ms"] if best and self.record["route"] == "video" else None


class Vectors:
    def __init__(self, con, config: Config):
        self.con, self.spec, self.client, self.options = con, config.role("embed"), config.client("embed"), config.options("embed")
        con.execute(VECTORS)

    def of(self, texts: list[str]) -> np.ndarray:
        keys = [hashlib.sha256(t.encode()).hexdigest() for t in texts]
        have = {}
        for k in dict.fromkeys(keys):
            row = self.con.execute("SELECT vec FROM vector WHERE text_hash = ? AND model_digest = ?", (k, self.spec["digest"])).fetchone()
            if row:
                have[k] = np.frombuffer(row[0], dtype="<f4")
        todo = [(k, t) for k, t in dict(zip(keys, texts)).items() if k not in have]
        for i in range(0, len(todo), 16):
            part = todo[i:i + 16]
            for (k, _), vec in zip(part, self.client.embed(self.spec["model"], [t for _, t in part], options=self.options)):
                v = np.asarray(vec, dtype="<f4")
                if len(v) != self.spec["dims"]:
                    raise ModelError(f"{self.spec['model']} gave {len(v)} numbers per text; the settings say {self.spec['dims']}.")
                v = v / (np.linalg.norm(v) or 1)
                have[k] = v
                self.con.execute("INSERT OR REPLACE INTO vector VALUES (?, ?, ?)", (k, self.spec["digest"], v.tobytes()))
            self.con.commit()
        return np.stack([have[k] for k in keys])


def brief_queries(brief: dict) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", brief["text"]) if len(s.strip()) > 20]
    return list(dict.fromkeys([brief["text"], *sentences]))


def judge(reader: Reader, material: Material, parts: list[tuple[int, str]], total_parts: int) -> dict:
    """Read the parts of one file against the brief. The strongest part speaks for the file."""
    best, answers, settings = None, [], {}
    evidence = material.evidence()
    for n, (offset, text) in enumerate(parts, 1):
        label = f" (part {n} of {total_parts})" if total_parts > 1 else ""
        user = f"BRIEF\n{material.brief['text']}\n\nABOUT THE FILE\n{material.facts()}\n\nFILE{label}\n{text}"
        answer = reader.ask("judge", prompts.JUDGE, user, prompts.JUDGE_SCHEMA)
        settings = answer.settings
        said = dict(answer.data)
        said["score"] = max(0, min(10, int(said["score"])))
        if said["group"] == "none":
            said["score"] = min(said["score"], 2)
        exact = find_quote(said["quote"], evidence) if said["quote"].strip() else None
        said["quote_found"] = exact is not None if said["quote"].strip() else None
        said["offset"] = offset
        answers.append(said)
        rank = (said["group"] != "none", said["score"])
        if best is None or rank > best[0]:
            best = (rank, said, exact)
    _, said, exact = best
    return {"group": said["group"], "score": said["score"], "reason": " ".join(said["reason"].split()), "quote": exact,
            "shows": said["shows"], "frame_ms": material.moment(exact, said["shows"], said["reason"]),
            "parts_read": len(parts), "parts": total_parts, "answers": answers, "settings": settings}


def rank(run: Path, config: Config, brief_id: str | None = None, *, guard=lambda: None, say=print) -> dict:
    con = db.connect(run / "run.db")
    brief_id = brief_id or db.get(con, "brief_id")
    row = con.execute("SELECT * FROM brief WHERE brief_id = ?", (brief_id,)).fetchone()
    if not row:
        raise SystemExit("This run has no brief. Run the triage with --brief first.")
    brief = {**json.loads(row["structured"] or "{}"), "text": row["text"]}
    limits, spec = config.limits, config.role("judge")
    began = time.monotonic()

    say("Comparing every file with the brief by meaning")
    records = con.execute("SELECT * FROM model_queue ORDER BY priority, record_id").fetchall()
    vectors = Vectors(con, config)
    asked = vectors.of(brief_queries(brief))
    items = []
    for n, record in enumerate(records, 1):
        guard()
        material = Material(con, record, brief)
        body = material.body()
        near, parts = 0.0, cut(body, limits["chunk_chars"], limits["chunk_overlap"])
        total_parts = len(parts)
        if body.strip():
            small = cut(body, EMBED_CHARS, EMBED_OVERLAP)
            close = (vectors.of([t for _, t in small]) @ asked.T).max(axis=1)
            near = float(close.max())
            if total_parts > limits["judge_chunks"]:
                def nearness(part):
                    inside = [c for (o, _), c in zip(small, close) if part[0] <= o < part[0] + len(part[1])]
                    return max(inside, default=0.0)
                keep = sorted(parts, key=lambda p: (-nearness(p), p[0]))[: limits["judge_chunks"]]
                parts = sorted(keep)
        items.append({"record": record, "near": near, "parts": parts, "total_parts": total_parts})
        if n % 100 == 0:
            say(f"  {n} of {len(records)}")
    by_near = sorted(items, key=lambda i: (-i["near"], i["record"]["record_id"]))
    for place, item in enumerate(by_near):
        item["near_place"] = place + 1
        item["near_share"] = 1 - place / max(1, len(items) - 1)
    meaning_s = time.monotonic() - began

    say("Reading every file against the brief")
    reader = Reader(run, config, con, say)
    allowed = limits.get("judge_files") or len(items)
    started = time.monotonic()
    for n, item in enumerate(by_near, 1):
        guard()
        record = item["record"]
        material = Material(con, record, brief)
        facts = (0.5 if material.in_window() else 0.0) + min(0.5, 0.25 * len(material.hits()))
        result, error = None, None
        if not item["parts"]:
            error = f"A picture of {record['width']} by {record['height']} pixels, too small to describe." if too_small(record, config) \
                else "No model could read this file, so it was not compared with the brief."
        elif n > allowed:
            error = f"Beyond the {allowed} files nearest the brief, so the judge did not read it."
        else:
            shape = (brief["text"], material.facts(), [t for _, t in item["parts"]], limits["chunk_chars"])

            def make(item=item, material=material) -> dict:
                said = judge(reader, material, item["parts"], item["total_parts"])
                return {"content": said["reason"], "settings": said.pop("settings"), "data": said}
            made = reader.once(record, "judgement", "judge", prompts.JUDGE_VERSION, shape, make)
            if made:
                result, version = json.loads(made["data"]), made["stage_version"]
            else:
                error = "The model's answer could not be used. Run the ranking again to retry."
        strength = result["score"] / 10 if result else 0.0
        score = WEIGHTS["judge"] * strength + WEIGHTS["meaning"] * item["near_share"] + WEIGHTS["facts"] * facts
        item["row"] = {
            "brief_id": brief_id, "record_id": record["record_id"], "grp": result["group"] if result else "none",
            "score": round(score, 4), "reason": result["reason"] if result else error, "quote": result and result["quote"],
            "frame_ms": result and result["frame_ms"], "model": spec["model"] if result else None,
            "model_digest": spec["digest"] if result else None, "prompt_version": prompts.JUDGE_VERSION if result else None,
            "settings": json.loads(made["settings"]) if result else None, "stage_version": version if result else RANK_VERSION,
            "created": now(), "error": error,
            "data": {"nearness": round(item["near"], 4), "nearness_place": item["near_place"], "judge_score": result and result["score"],
                     "facts": facts, "parts_read": result["parts_read"] if result else 0, "parts": item["total_parts"],
                     "shows": result and result["shows"], "weights": WEIGHTS, "rank_version": RANK_VERSION}}
        if n % 25 == 0:
            say(f"  {n} of {len(items)}")
    rows = sorted((i["row"] for i in items), key=lambda r: (-r["score"], r["record_id"]))
    con.execute("DELETE FROM ranking WHERE brief_id = ?", (brief_id,))
    for position, r in enumerate(rows, 1):
        db.put(con, "ranking", {**r, "position": position}, replace=True)
    con.commit()
    counts = {g: sum(r["grp"] == g for r in rows) for g in (*GROUPS, "none")}
    out = {"brief_id": brief_id, "ranked": len(rows), "groups": counts, "judged": reader.made + reader.kept,
           "judged_now": reader.made, "failed": reader.failed,
           "not_judged": sum(r["error"] is not None for r in rows),
           "read_in_part": sum(0 < r["data"]["parts_read"] < r["data"]["parts"] for r in rows),
           "seconds": {"meaning": round(meaning_s, 1), "judge": round(time.monotonic() - started, 1)}}
    con.close()
    return out


def coverage(run: Path, brief_id: str | None = None) -> str:
    """Every file in one sentence of counts that add up to the total."""
    con = db.connect(run / "run.db")
    brief_id = brief_id or db.get(con, "brief_id")
    names = {"queued": "for the models", "known": "known system files", "duplicate": "exact copies", "container": "opened containers",
             "set_aside": "set aside", "flagged": "flagged for a person", "unreadable": "unreadable"}
    counts = dict(con.execute("SELECT disposition, count(*) FROM record GROUP BY disposition").fetchall())
    total = sum(counts.values())
    read = con.execute("""SELECT count(*) FROM model_queue q WHERE EXISTS (SELECT 1 FROM reading x WHERE x.sha256 = q.sha256
                          AND x.error IS NULL AND x.kind != 'judgement')""").fetchone()[0]
    groups = dict(con.execute("SELECT grp, count(*) FROM ranking WHERE brief_id = ? AND error IS NULL GROUP BY grp", (brief_id,)).fetchall())
    part = con.execute("""SELECT count(*) FROM ranking WHERE brief_id = ? AND json_extract(data, '$.parts_read') > 0
                          AND json_extract(data, '$.parts_read') < json_extract(data, '$.parts')""", (brief_id,)).fetchone()[0]
    con.close()
    listed = "; ".join(f"{counts[k]:,} {names.get(k, k)}" for k in sorted(counts, key=lambda k: -counts[k]))
    text = (f"{total:,} files: {listed}. {read:,} read by a model; {sum(groups.values()):,} compared with the brief: "
            f"{groups.get('fits', 0):,} fit it, {groups.get('against', 0):,} go against it, {groups.get('outside', 0):,} "
            f"matter outside it, {groups.get('none', 0):,} look unrelated.")
    return text + (f" The judge read {part:,} long files in part." if part else "")
