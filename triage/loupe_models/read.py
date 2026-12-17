"""Stage 4: every file in the queue is read by the model its route names.

One reading is one row in ``reading``. A stopped run continues: a reading that exists for the same bytes, model digest,
prompt version and settings is never made again. A failed one is kept with its reason and tried again on the next run.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import threading
import time
import zlib
from pathlib import Path

from loupe_triage import db

from . import READ_VERSION, engine, media, prompts
from .client import ModelError, ServerDown
from .config import Config

TEXT_ROUTES = ("document", "mail", "chat", "browsing")
LANES = (("image", "scan"), (*TEXT_ROUTES, "audio"), ("video",))
FAILURES = (ModelError, media.MediaError, OSError, ValueError, KeyError)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def stored(run: Path, sha256: str) -> Path:
    return run / "store" / sha256[:2] / sha256


def clock(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def unclear(segment: dict) -> bool:
    """Whisper's own signs that it is inventing: unlikely words, or the same words over and over."""
    text = segment["text"].encode()
    return (segment.get("avg_logprob") or 0) < -1.0 or (len(text) > 60 and len(text) / len(zlib.compress(text)) > 2.4)


def said(transcript: dict | None) -> str:
    """The clear part of a transcript, with its times. Unclear lines stay in the transcript and go to no other model."""
    if not transcript:
        return ""
    return "\n".join(f"[{clock(s['start_ms'])}] {s['text']}" for s in json.loads(transcript["segments"] or "[]") if not s["unclear"])


def too_small(record, config: Config) -> bool:
    size = config.limits["smallest_picture"]
    return record["route"] == "image" and bool(record["width"] and record["height"]) and max(record["width"], record["height"]) < size


def extracted(con, sha256: str) -> dict | None:
    """The text taken from the file without a model: its own text first, else the OCR."""
    rows = {r["kind"]: dict(r) for r in con.execute("SELECT * FROM extract WHERE sha256 = ?", (sha256,))}
    for kind in ("text", "ocr"):
        if rows.get(kind) and (rows[kind]["text"] or "").strip():
            return rows[kind]
    return None


def aside(data: dict) -> dict:
    return {prompts.REPEATED: data[prompts.REPEATED]} if data.get(prompts.REPEATED) else {}


def frame_lines(frames: list[dict]) -> str:
    return "\n".join(f"[{clock(f['ms'])}] {f['description']}" + (f" Words shown: {f['visible_text']}" if f["visible_text"] else "")
                     for f in frames)


def mend(con, say=print) -> int:
    """Set aside, in readings already stored, what only repeats the instruction. A reading left with nothing is made again."""
    mended = 0
    for row in con.execute(f"SELECT * FROM reading WHERE error IS NULL AND prompt_version IN ({','.join('?' * len(prompts.TEXTS))})",
                           tuple(prompts.TEXTS)).fetchall():
        system, data, frames = prompts.TEXTS[row["prompt_version"]], json.loads(row["data"] or "{}"), json.loads(row["keyframes"] or "[]")
        new, seen = prompts.set_aside(data, system), [prompts.set_aside(f, system) for f in frames]
        empty = not frames and prompts.repeats(row["content"], system) or \
            any("description" in f.get(prompts.REPEATED, {}) for f in seen)
        if new == data and seen == frames and not empty:
            continue
        con.execute("UPDATE reading SET data = ?, keyframes = ?, content = ?, error = ? WHERE reading_id = ?",
                    (json.dumps(new, ensure_ascii=False), json.dumps(seen, ensure_ascii=False) if frames else row["keyframes"],
                     frame_lines(seen) if frames else row["content"],
                     "The model repeated the instruction and said nothing about the file." if empty else None, row["reading_id"]))
        mended += 1
    con.commit()
    if mended:
        say(f"{mended} stored readings held words of the instruction as if they were the file's. They are set aside.")
    return mended


class Reader:
    """Makes the readings of one lane. Each lane has its own database connection."""

    def __init__(self, run: Path, config: Config, con, say=print):
        self.run, self.config, self.con, self.say = run, config, con, say
        self.made = self.kept = self.failed = self.small = self.adopted = 0
        self.seconds: dict[str, float] = {}

    # --- storing ----------------------------------------------------------------------------------------------------

    def once(self, record, kind: str, role: str, prompt_version: str, shape: tuple, make) -> dict | None:
        """The reading of this kind, made now unless an identical one is already stored."""
        spec = self.config.role(role)
        version = self.config.stage_version(READ_VERSION, spec.get("options"), spec.get("side"), shape)
        key = (record["sha256"], kind, spec["digest"], prompt_version, version)
        have = self.con.execute("""SELECT * FROM reading WHERE sha256 = ? AND kind = ? AND model_digest = ? AND
                                   prompt_version = ? AND stage_version = ?""", key).fetchone()
        if have and not have["error"]:
            self.kept += 1
            return dict(have)
        started, clock0 = now(), time.monotonic()
        row = {"reading_id": hashlib.sha256("|".join(key).encode()).hexdigest()[:20], "sha256": record["sha256"],
               "record_id": record["record_id"], "route": record["route"], "kind": kind, "model": spec["model"],
               "model_digest": spec["digest"], "prompt_version": prompt_version, "stage_version": version,
               "started": started}
        try:
            row |= make()
        except ServerDown:
            raise
        except FAILURES as error:
            row["error"] = str(error)[:500] or type(error).__name__
            self.failed += 1
            self.say(f"  {record['path']}: {row['error']}")
        else:
            self.made += 1
        row["finished"] = now()
        db.put(self.con, "reading", row, replace=True)
        self.con.commit()
        self.seconds[kind] = self.seconds.get(kind, 0) + time.monotonic() - clock0
        return None if row.get("error") else {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                                              for k, v in row.items()}

    # --- asking -----------------------------------------------------------------------------------------------------

    def ask(self, role: str, system: str, user: str, schema=None, images=None, odds=False, needs: str | None = None):
        """One answer. A value that only repeats the instruction is set aside; ``needs`` names the one that must be there."""
        spec = self.config.role(role)
        client = self.config.client(role)
        held = client.digest(spec["model"])
        if held != spec["digest"]:
            raise ModelError(f"{spec['model']} on the server is {held[:12]}; the settings pin {spec['digest'][:12]}.")

        def chat(**more):
            answer = client.chat(spec["model"], system, user, options={**self.config.options(role), **more}, schema=schema,
                                 images=images, odds=odds)
            if schema is not None:
                answer.data = prompts.set_aside(answer.data, system)
                if needs and needs in answer.data.get(prompts.REPEATED, {}):
                    raise ModelError(f"The answer from {spec['model']} repeats the instruction and says nothing about the file.")
            return answer

        try:
            return chat()
        except ModelError as error:
            # A small model can repeat itself, or its instruction. One more try with repeats discouraged.
            if schema is None or "The answer from" not in str(error):
                raise
            return chat(repeat_penalty=1.3)

    # --- routes -----------------------------------------------------------------------------------------------------

    def look(self, jpeg: bytes, prompt: str) -> dict:
        answer = self.ask("image", prompt, "Describe this picture.", prompts.IMAGE_SCHEMA, [jpeg], needs="description")
        return {"content": answer.data["description"].strip(), "settings": answer.settings,
                "data": {"visible_text": answer.data["visible_text"].strip(), "shown_time": answer.data["shown_time"].strip(),
                         "tokens_in": answer.tokens_in, "tokens_out": answer.tokens_out, **aside(answer.data)}}

    def image(self, record) -> None:
        if too_small(record, self.config):
            self.small += 1
            return
        side = self.config.role("image")["side"]
        self.once(record, "description", "image", prompts.IMAGE_VERSION, (),
                  lambda: self.look(media.picture(stored(self.run, record["sha256"]), side), prompts.IMAGE))

    def scan(self, record) -> None:
        limit, side = self.config.limits["page_limit"], self.config.role("page")["side"]
        file = stored(self.run, record["sha256"])

        def make() -> dict:
            pdf = record["true_type"] == "application/pdf"
            total = media.page_count(file) if pdf else 1
            parts, clipped, settings = [], [], {}
            for n in range(1, min(total, limit) + 1):
                jpeg = media.page(file, n, side) if pdf else media.picture(file, side)
                answer = self.ask("page", "", prompts.PAGE, images=[jpeg])
                settings = answer.settings
                parts.append(answer.text)
                if answer.clipped:
                    clipped.append(n)
            return {"content": "\n\n".join(parts), "settings": settings,
                    "data": {"pages": total, "pages_read": len(parts), "pages_cut_short": clipped}}
        page = self.once(record, "image_text", "page", prompts.PAGE_VERSION, (limit,), make)
        ocr = extracted(self.con, record["sha256"])
        text = ocr["text"] if ocr else (page["content"] or "") if page else ""
        if not self.read_as_is(text, ocr["language"] if ocr else None):
            self.summarise(record, text, "ocr" if ocr else "image_text")

    def summarise(self, record, text: str, basis: str) -> None:
        if not text.strip():
            return
        size = self.config.limits["chunk_chars"]

        def make() -> dict:
            part = text if len(text) <= size else text[: size * 3 // 4] + "\n[...]\n" + text[-(size // 4):]
            answer = self.ask("summary", prompts.SUMMARY, f"NAME\n{record['name']}\n\nFILE\n{part}", prompts.SUMMARY_SCHEMA,
                              needs="summary")
            found = {k: [v for v in answer.data[k] if v and v.casefold() in text.casefold()] for k in ("people", "places", "times")}
            return {"content": answer.data["summary"].strip(), "settings": answer.settings,
                    "data": {**found, "basis": basis, "characters": len(text), "characters_read": min(len(text), size),
                             "tokens_in": answer.tokens_in, "tokens_out": answer.tokens_out, **aside(answer.data)}}
        shape = (size, hashlib.sha256(text.encode()).hexdigest())
        self.once(record, "summary", "summary", prompts.SUMMARY_VERSION, shape, make)

    def read_as_is(self, text: str, language: str | None) -> bool:
        """Short and in English: a person and the judge read the words themselves, where the settings save the time."""
        return self.config.limits["summarise"] == "needed" and len(text) <= 3000 and (language or "en").casefold() in ("en", "english")

    def words(self, record) -> None:
        text = extracted(self.con, record["sha256"])
        if text and self.read_as_is(text["text"], text["language"]):
            return
        if text:
            self.summarise(record, text["text"], text["kind"])
        else:
            self.once(record, "summary", "summary", prompts.SUMMARY_VERSION, ("no text",), self._no_text)

    @staticmethod
    def _no_text():
        raise ValueError("No text was found in this file.")

    def hear(self, record) -> dict | None:
        def make() -> dict:
            settings = self.config.role("speech")["options"]
            sound = media.wav(stored(self.run, record["sha256"]))
            reply = self.config.client("speech").transcribe(sound, settings)
            segments = [{"start_ms": int(s["start"] * 1000), "end_ms": int(s["end"] * 1000), "speaker": None,
                         "text": s["text"].strip(), "unclear": unclear(s)} for s in reply.get("segments") or [] if s["text"].strip()]
            return {"content": "\n".join(f"[{clock(s['start_ms'])}] {'(unclear) ' if s['unclear'] else ''}{s['text']}" for s in segments),
                    "segments": segments, "language": reply.get("detected_language") if segments else None, "settings": settings,
                    "data": {"seconds": round((len(sound) - 44) / 32000, 1), "speech_seconds": round(sum(s["end_ms"] - s["start_ms"] for s in segments) / 1000, 1),
                             "voice_digest": self.config.role("speech")["voice_digest"]}}
        return self.once(record, "transcript", "speech", "none", (), make)

    def audio(self, record) -> None:
        heard = self.hear(record)
        if heard and not self.read_as_is(said(heard), heard["language"]):
            self.summarise(record, said(heard), "transcript")

    def video(self, record) -> None:
        limits, side = self.config.limits, self.config.role("image")["side"]
        file = stored(self.run, record["sha256"])
        shape = tuple(limits[k] for k in ("frame_limit", "frame_every_s", "scene_change"))

        def make() -> dict:
            about = media.probe(file)
            times, total = media.frame_times(file, about["seconds"], limits["scene_change"], limits["frame_every_s"], limits["frame_limit"])
            folder = self.run / "keyframes" / record["sha256"]
            folder.mkdir(parents=True, exist_ok=True)
            frames, settings = [], {}
            for ms in times:
                jpeg = media.frame(file, ms)
                (folder / f"{ms}.jpg").write_bytes(jpeg)
                seen = self.look(media.picture(jpeg, side), prompts.FRAME)
                settings = seen["settings"]
                frames.append({"ms": ms, "path": f"keyframes/{record['sha256']}/{ms}.jpg", "description": seen["content"],
                               "visible_text": seen["data"]["visible_text"], "shown_time": seen["data"]["shown_time"],
                               **aside(seen["data"])})
            return {"content": frame_lines(frames), "keyframes": frames, "settings": settings,
                    "data": {"seconds": about["seconds"], "frames_read": len(frames), "frames_found": total, "sound": about["sound"]}}
        seen = self.once(record, "description", "image", prompts.FRAME_VERSION, shape, make)
        heard = None
        if not seen or json.loads(seen["data"])["sound"]:
            heard = self.hear(record)
        both = "\n\n".join(p for p in ("PICTURE\n" + seen["content"] if seen else "",
                                       "SOUND\n" + said(heard) if said(heard) else "") if p)
        self.summarise(record, both, "frames and transcript")

    def adopt(self, record) -> bool:
        """Take what Loupe's reader made of this file. True when that covers it, so no other model need look."""
        try:
            found = engine.load(self.run, record["sha256"])
        except (engine.DocumentError, ValueError, KeyError) as error:
            self.say(f"  {record['path']}: {error}")
            found = None
        if not found:
            return False
        doc, digest = found
        refused = doc["state"] == "refused"
        models = (doc.get("reader") or {}).get("models") or []
        whole = {"kind": "document", "content": doc["text"], "model": (doc.get("reader") or {}).get("name") or "Loupe evidence engine",
                 "model_digest": digest, "prompt_version": "none", "settings": {"models": models},
                 "data": {"file": f"documents/{record['sha256']}.json", "state": doc["state"], "reason": doc["reason"]},
                 "error": f"Loupe's reader refused it: {doc['reason']}" if refused else None}
        for row in [whole, *([] if refused else engine.readings(doc, clock))]:
            version = f"reader+{digest[:8]}"
            key = (record["sha256"], row["kind"], row["model_digest"], row["prompt_version"], version)
            if self.con.execute("""SELECT 1 FROM reading WHERE sha256 = ? AND kind = ? AND model_digest = ? AND prompt_version = ?
                                   AND stage_version = ?""", key).fetchone():
                self.kept += 1
                continue
            db.put(self.con, "reading", {"reading_id": hashlib.sha256("|".join(key).encode()).hexdigest()[:20], "sha256": record["sha256"],
                                         "record_id": record["record_id"], "route": record["route"], "stage_version": version,
                                         "started": doc.get("read_at"), "finished": doc.get("read_at"), **row}, replace=True)
            self.made += 1
        self.con.commit()
        self.adopted += not refused
        have = {r[0] for r in self.con.execute("SELECT kind FROM reading WHERE sha256 = ? AND error IS NULL", (record["sha256"],))}
        needs = {"image": {"description"}, "video": {"description"}, "audio": {"transcript"}}.get(record["route"], set())
        if refused or not needs <= have:
            return False
        if record["route"] in ("audio", "video", "scan"):
            self.summarise(record, doc["text"], "the reader's document")
        return True

    def read(self, record) -> None:
        route = record["route"]
        if route in engine.ROUTES and not too_small(record, self.config) and self.adopt(record):
            return
        if route in TEXT_ROUTES:
            self.words(record)
        elif route in ("image", "scan", "audio", "video"):
            getattr(self, route)(record)
        else:
            self.say(f"  {record['path']}: no model reads the kind '{route}'.")
            self.failed += 1


def queue(con, routes) -> list:
    marks = ",".join("?" * len(routes))
    return con.execute(f"""SELECT * FROM model_queue WHERE route IN ({marks}) ORDER BY priority,
                           CASE route WHEN 'scan' THEN 1 ELSE 0 END, record_id""", routes).fetchall()


def read_all(run: Path, config: Config, *, routes=None, limit: int | None = None, guard=lambda: None, say=print) -> dict:
    """Read the queue. The picture lane and the text lane run side by side: they use different models."""
    totals, lock, errors = {"made": 0, "kept": 0, "failed": 0, "small": 0, "adopted": 0, "files": 0, "seconds": {}}, threading.Lock(), []

    con = db.connect(run / "run.db")
    mend(con, say)
    con.close()

    def lane(names) -> None:
        con = db.connect(run / "run.db")
        try:
            reader = Reader(run, config, con, say)
            rows = queue(con, [n for n in names if not routes or n in routes])
            rows = rows[:limit] if limit else rows
            for n, record in enumerate(rows, 1):
                guard()
                reader.read(record)
                if n % 25 == 0 or n == len(rows):
                    say(f"  {', '.join(names)}: {n} of {len(rows)}")
                if errors:
                    break
            with lock:
                for k in ("made", "kept", "failed", "small", "adopted"):
                    totals[k] += getattr(reader, k)
                totals["files"] += len(rows)
                for k, v in reader.seconds.items():
                    totals["seconds"][k] = round(totals["seconds"].get(k, 0) + v, 1)
        except BaseException as error:      # handed to the caller below
            errors.append(error)
        finally:
            con.close()

    if config.side_by_side:
        threads = [threading.Thread(target=lane, args=(names,), daemon=True) for names in LANES[:2]]
        for t in threads:
            t.start()
        for t in threads:
            while t.is_alive():
                t.join(0.5)
        rest = LANES[2:]
    else:
        rest = LANES
    for names in rest:
        if not errors:
            lane(names)
    if errors:
        raise errors[0]
    return totals
