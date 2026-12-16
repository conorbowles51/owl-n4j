"""Loupe's own reader in stage 4, so a file reads the same whichever way it enters Loupe.

The reader runs in Loupe's engine image and writes ``documents/<sha256>.json`` in the run folder. ``work_list`` writes
what it should read; ``adopt`` turns a finished document into this run's readings. A file it did not read, or refused,
is read by stage 4's own readers.

  python -m loupe_models list --out RUN                            writes RUN/documents/list.jsonl
  python -m app.read_file --list RUN/documents/list.jsonl          in the engine image, the run folder mounted at one path
  python -m loupe_models read --out RUN                            takes the documents, reads what is left
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
from pathlib import Path

FORMAT, VERSION = "loupe-extracted-document", 1
ROUTES = ("document", "scan", "image", "audio", "video")
EXTENSIONS = {"image/jpeg": ".jpg", "audio/ogg": ".ogg", "audio/x-wav": ".wav", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a",
              "text/plain": ".txt", "video/quicktime": ".mov", "image/heic": ".heic", "message/rfc822": ".eml"}


class DocumentError(ValueError):
    """The reader's document does not belong to this file or is of another version."""


def file_name(record) -> str:
    """The file's name with the ending its content calls for: the reader chooses by the ending, and names can lie."""
    right = EXTENSIONS.get(record["true_type"]) or mimetypes.guess_extension(record["true_type"] or "") or ""
    name = record["name"] or record["sha256"][:12]
    if not right or (mimetypes.guess_type(name)[0] == record["true_type"]) or name.lower().endswith(right):
        return name
    return name + right


def work_list(run: Path, rows, seen_at: str | None = None, skip=lambda record: False) -> int:
    """Write the list for the reader. ``seen_at`` is the run folder's path inside the engine container."""
    folder, base = run / "documents", Path(seen_at or run)
    folder.mkdir(exist_ok=True)
    lines = []
    for r in rows:
        if r["route"] in ROUTES and not skip(r) and not (folder / f"{r['sha256']}.json").exists():
            lines.append(json.dumps({"path": str(base / "store" / r["sha256"][:2] / r["sha256"]), "name": file_name(r),
                                     "out": str(base / "documents" / f"{r['sha256']}.json")}, ensure_ascii=False))
    (folder / "list.jsonl").write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    return len(lines)


def load(run: Path, sha256: str) -> tuple[dict, str] | None:
    """(the document, the hash of its file), or None when the reader has not read this file."""
    path = run / "documents" / f"{sha256}.json"
    if not path.exists():
        return None
    body = path.read_bytes()
    doc = json.loads(body)
    if doc.get("format") != FORMAT or doc.get("version") != VERSION:
        raise DocumentError("The reader's document is of a version this tool does not know.")
    if doc["source"]["sha256"] != sha256:
        raise DocumentError("The reader's document was made from another file.")
    return doc, hashlib.sha256(body).hexdigest()


def readings(doc: dict, clock) -> list[dict]:
    """The document's layers as rows of ``reading``: one description, one transcript, one text, as it has them."""
    layers: dict[str, list] = {}
    for layer in (doc.get("reading") or {}).get("layers") or []:
        layers.setdefault(layer["kind"], []).append(layer)

    def items(kind):
        return [(layer, i) for layer in layers.get(kind, []) for i in layer.get("items") or []]

    def row(kind, source, **more):
        made = source["producer"]
        return {"kind": kind, "model": made["name"], "model_digest": made.get("digest") or made.get("version") or "",
                "prompt_version": made.get("prompt_version") or "none", "settings": made.get("settings") or {}, **more}

    def moment(item) -> int | None:
        a = item["anchor"]
        return a.get("frame_ms", a.get("start_ms"))

    out, timed = [], doc.get("reading", {}).get("file", {}).get("kind") == "video"
    words: dict = {}
    for _, i in items("ocr"):
        words.setdefault(moment(i), []).append(i["text"])
    if layers.get("description"):
        thumbs = {i["anchor"].get("frame_ms"): i["thumbnail"]["path"] for _, i in items("scenes") if i.get("thumbnail")}
        seen = items("description")
        lines, frames = [], []
        for _, i in seen:
            ms, shown = moment(i), "\n".join(words.get(moment(i), []))
            lines.append(f"[{clock(ms)}] {i['text']}" + (f" Words shown: {shown}" if shown else "") if timed and ms is not None else i["text"])
            if timed and ms is not None:
                frames.append({"ms": ms, "path": thumbs.get(ms, ""), "description": i["text"], "visible_text": shown, "shown_time": ""})
        if seen:
            out.append(row("description", layers["description"][0], content="\n".join(lines), keyframes=frames or None,
                           data={"visible_text": "" if timed else "\n".join(words.get(None, [])), "shown_time": ""}))
    if items("ocr") and not timed:
        out.append(row("image_text", layers["ocr"][0], content="\n".join(i["text"] for _, i in items("ocr")), data={}))
    if layers.get("speech"):
        first = layers["speech"][0]
        if first["state"] in ("read", "partial"):
            segments = [{"start_ms": i["anchor"]["start_ms"], "end_ms": i["anchor"]["end_ms"], "speaker": i.get("speaker"),
                         "text": i["text"], "unclear": bool(i.get("unclear"))} for _, i in items("speech")]
            language = next((i["language"] for _, i in items("speech") if i.get("language")), None)
            out.append(row("transcript", first, segments=segments, language=language, data={"notes": first.get("notes") or []},
                           content="\n".join(f"[{clock(s['start_ms'])}] {s['text']}" for s in segments)))
    return out
