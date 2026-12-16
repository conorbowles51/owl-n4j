"""Read files into Loupe's own extracted document, outside the job pipeline (no database, queue or graph).

The same ``extract_text`` every upload goes through, so a file reads the same whichever way it enters Loupe. The
evidence triage tool calls this; the import into Loupe takes the result and starts at the stage after extraction.

  python -m app.read_file --out FOLDER FILE [FILE ...]        one <name>.<first 12 of the SHA-256>.json per file
  python -m app.read_file --list FILES.jsonl                  one {"path", "name"?, "out"} a line; also "-" for stdin

Each result is one JSON object (``FORMAT``, ``VERSION``):

  source    name, size and sha256 of the file that was read
  state     "read"; "partial" when the reader says a part could not be read (the gaps are in metadata and in the
            text); "refused" when nothing could be read, with the reason in words. A file is never left out.
  text      the document's text
  metadata  what the reader keeps with a text: page_spans (page, start_char, end_char, how the page was read),
            transcription_segments (id, start, end, text, speaker) of a recording, audio_segments (the same) of a
            video's sound, frames (time and text) of a video
  tables    the tables kept apart from the text
  reading   the layered reading (triage/READING-FORMAT.md) when the reader made one; otherwise the key is absent
  reader    what read it: each model's name, digest and settings, the OCR program and the reader's version

Model output in it is a reading, not a finding: the text names the model beside what it wrote. One line of JSON per
file goes to standard output as it finishes. Decision: a function and a command, not an engine call, because triage
runs on machines with no Loupe running. Reverse: triage must share the engine's queue.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import local_models
from app.pipeline.extract_text import ExtractedDocument, extract_text
from app.services.cost_tracking import outside_jobs

FORMAT = "loupe-extracted-document"
VERSION = 1
READER = "extract_text:v2"


def sha256_of(path: str | os.PathLike) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=1)
def _tesseract() -> str | None:
    try:
        done = subprocess.run(["tesseract", "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = (done.stdout or done.stderr or "").splitlines()
    return lines[0].strip() if lines else None


def _reader(metadata: dict[str, Any]) -> dict[str, Any]:
    reader: dict[str, Any] = {"name": "Loupe evidence engine", "version": READER, "ocr": _tesseract(), "models": []}
    used = {metadata.get("image_model"), *(
        (span.get("model_origin") or {}).get("model") for span in metadata.get("page_spans") or [])} - {None}
    for model_id in sorted(used):
        if local_models.enabled():
            reader["models"].append({"model": model_id, **local_models.run_record(model_id)})
        else:
            reader["models"].append({"model": model_id})
    speech = metadata.get("transcription_model")
    if speech:
        config = local_models.config()["speech"] if local_models.enabled() else {}
        reader["speech"] = {"model": speech, "sha256": config.get("sha256"), "tells_speakers_apart": not config}
    reader["on_this_machine"] = local_models.enabled()
    return reader


async def read(path: str | os.PathLike, name: str | None = None, **options: Any) -> dict[str, Any]:
    """One file as the envelope above. Never raises for what is wrong with the file; a model server that does not
    answer is raised, because the file itself can still be read later."""
    path = Path(path)
    name = name or path.name
    if local_models.enabled():
        outside_jobs.set(True)  # nothing to pay and no database to write to; the reading itself names its models
    started = time.monotonic()
    before = await asyncio.to_thread(sha256_of, path)
    found: dict[str, Any] = {
        "format": FORMAT, "version": VERSION, "source": {"name": name, "size": path.stat().st_size, "sha256": before},
        "state": "read", "reason": None, "text": "", "metadata": {}, "tables": []}
    try:
        document = await extract_text(str(path), name, **options)
    except local_models.LocalModelUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - said against the file, which stays in the list
        found.update(state="refused", reason=str(exc)[:1000] or type(exc).__name__)
    else:
        metadata = dict(document.metadata)
        if (layers := metadata.pop("reading", None)) is not None:
            found["reading"] = layers
        found.update(text=document.text, metadata=metadata, tables=document.tables)
        gaps = document.metadata.get("extraction_gaps")
        if document.metadata.get("extraction_incomplete") or gaps:
            found.update(state="partial", reason="; ".join(gaps or []) or "A part of this file could not be read.")
    found["reader"] = _reader(found["metadata"])
    found["read_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    found["seconds"] = round(time.monotonic() - started, 1)
    if await asyncio.to_thread(sha256_of, path) != before:
        raise RuntimeError(f"{name} changed while it was being read; this reading is not kept")
    return json.loads(json.dumps(found, ensure_ascii=False, default=str))


def load(reading: dict[str, Any], path: str | os.PathLike | None = None) -> ExtractedDocument:
    """The extracted document of a stored reading, ready for the stage after extraction. With ``path``, the reading
    must be of exactly that file. A refused reading raises with its reason."""
    if reading.get("format") != FORMAT or reading.get("version") != VERSION:
        raise ValueError("This is not a reading made by this version of Loupe's reader")
    if path is not None and sha256_of(path) != reading["source"]["sha256"]:
        raise ValueError("This reading is of a different file: the SHA-256 does not match")
    if reading["state"] == "refused":
        raise ValueError(reading["reason"])
    metadata = dict(reading["metadata"])
    if reading.get("reading") is not None:
        metadata["reading"] = reading["reading"]
    return ExtractedDocument(text=reading["text"], metadata=metadata, tables=reading["tables"])


async def _run(wanted: list[dict[str, str]]) -> int:
    refused = 0
    for item in wanted:
        found = await read(item["path"], item.get("name"))
        out = item["out"]
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out + ".writing", "w", encoding="utf-8") as handle:
            json.dump(found, handle, ensure_ascii=False)
        os.replace(out + ".writing", out)
        refused += found["state"] == "refused"
        print(json.dumps({"path": item["path"], "out": out, "sha256": found["source"]["sha256"],
                          "state": found["state"], "reason": found["reason"], "seconds": found["seconds"]}), flush=True)
    return refused


def main() -> int:
    parser = argparse.ArgumentParser(description="Read files into Loupe's extracted-document JSON.")
    parser.add_argument("files", nargs="*")
    parser.add_argument("--out", help="folder for the results")
    parser.add_argument("--list", dest="listed", help="JSON lines of {path, name, out}; - for standard input")
    args = parser.parse_args()
    if args.listed:
        source = sys.stdin if args.listed == "-" else open(args.listed, encoding="utf-8")
        wanted = [json.loads(line) for line in source if line.strip()]
    elif args.files and args.out:
        wanted = [{"path": f, "out": str(Path(args.out, f"{Path(f).name}.{sha256_of(f)[:12]}.json"))}
                  for f in args.files]
    else:
        parser.error("give files and --out, or --list")
    asyncio.run(_run(wanted))
    return 0


if __name__ == "__main__":
    sys.exit(main())
