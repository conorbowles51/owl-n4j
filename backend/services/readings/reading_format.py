"""The reading format, version 1 (``triage/READING-FORMAT.md``): build one, check one, join its items to the text.

Standard library only: the evidence engine, the triage tool and the backend all import it.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Iterable

FORMAT, VERSION = "loupe-reading", 1
KINDS = ("text", "ocr", "description", "objects", "people", "speech", "sound", "scenes", "metadata", "embedding", "events", "checks")
STATES = ("read", "partial", "failed", "not_run")
FILE_KINDS = ("document", "image", "audio", "video")
METADATA_FIELDS = ("time", "place", "device", "other")
PARSED_TYPES = ("date", "time", "datetime", "plate", "phone", "amount", "speed", "place")
# The key that holds an item's own words, by kind: what a person corrects, and what search reads.
WORDS = {"text": "text", "ocr": "text", "description": "text", "objects": "label", "people": "text", "speech": "text",
         "sound": "label", "events": "text", "metadata": "printed"}


class ReadingError(ValueError):
    """The reading cannot be used. The message says why in words a person can read."""


# --- building -----------------------------------------------------------------------------------------------------------

def producer(made_by: str, name: str, *, version: str | None = None, digest: str | None = None,
             prompt_version: str | None = None, settings: dict | None = None) -> dict[str, Any]:
    found = {"made_by": made_by, "name": name, "version": version, "digest": digest, "prompt_version": prompt_version}
    return {**{k: v for k, v in found.items() if v}, "settings": settings or {}}


def clean_box(box: Iterable[float] | None) -> list[float] | None:
    """The box inside the picture, or None when it has no area there. Nothing is guessed from a broken box."""
    try:
        left, top, right, bottom = (float(v) for v in box or ())
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (left, top, right, bottom)):
        return None
    if left < -0.02 or top < -0.02 or right > 1.02 or bottom > 1.02:  # more than a rounding step outside
        return None
    left, top, right, bottom = (round(min(1.0, max(0.0, v)), 4) for v in (left, top, right, bottom))
    return [left, top, right, bottom] if right > left and bottom > top else None


def anchor(*, page: int | None = None, start_ms: float | None = None, end_ms: float | None = None,
           frame_ms: float | None = None, box: Iterable[float] | None = None) -> dict[str, Any]:
    found: dict[str, Any] = {}
    if page is not None:
        found["page"] = int(page)
    if start_ms is None and frame_ms is not None:
        start_ms = frame_ms
    if start_ms is not None:
        start = max(0, int(round(start_ms)))
        found["start_ms"], found["end_ms"] = start, max(start, int(round(start if end_ms is None else end_ms)))
        if frame_ms is not None:
            found["frame_ms"] = min(max(int(round(frame_ms)), start), found["end_ms"])
    inside = clean_box(box) if box is not None else None
    if inside and ("start_ms" not in found or "frame_ms" in found):
        found["box"] = inside
    return found or {"whole": True}


def layer(kind: str, number: int, made_by: dict[str, Any], items: list[dict[str, Any]] | None = None, *,
          state: str = "read", reason: str | None = None, notes: list[str] | None = None) -> dict[str, Any]:
    """A layer with its items numbered."""
    layer_id = f"{kind}-{number}"
    made = {"id": layer_id, "kind": kind, "producer": made_by, "state": state, "reason": reason,
            "items": [{"id": f"{layer_id}:{n}", **item} for n, item in enumerate(items or [], 1)]}
    if notes:
        made["notes"] = notes
    return made


def reading(file: dict[str, Any], layers: list[dict[str, Any]], anchors: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"format": FORMAT, "version": VERSION, "file": file, "layers": layers, "text_anchors": anchors or []}


def items(found: dict[str, Any], *kinds: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Every (layer, item) of these kinds, or of all."""
    return [(one, item) for one in found.get("layers") or [] if not kinds or one.get("kind") in kinds
            for item in one.get("items") or []]


def words(kind: str, item: dict[str, Any]) -> str:
    return str(item.get(WORDS.get(kind, "text")) or "").strip()


def item_key(kind: str, item: dict[str, Any]) -> str:
    """The same for the same words at the same place, whichever reading they are in, so that what a person said about
    an item still holds when the file is read again and gives the item again."""
    where = {k: v for k, v in (item.get("anchor") or {}).items()}
    body = json.dumps([kind, where, words(kind, item), item.get("person"), item.get("name"), item.get("source")],
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# --- joining items to the text ------------------------------------------------------------------------------------------

class TextBuilder:
    """Writes the flat text and, as it goes, where each item's words are in it."""

    def __init__(self) -> None:
        self.parts: list[str] = []
        self.length = 0
        self.anchors: list[dict[str, Any]] = []

    def add(self, text: str, item: str | None = None) -> "TextBuilder":
        start = self.length
        self.parts.append(text)
        self.length += len(text)
        if item and text:
            self.anchors.append({"start_char": start, "end_char": self.length, "item": item})
        return self

    @property
    def text(self) -> str:
        return "".join(self.parts)


def find_anchors(text: str, found: list[tuple[str, str]], start: int = 0, end: int | None = None) -> list[dict[str, Any]]:
    """Anchors for (item id, words) pairs that stand in this order in ``text``. Words that are not there get none."""
    stop, at, anchors = len(text) if end is None else end, start, []
    for item_id, said in found:
        said = said.strip()
        place = text.find(said, at, stop) if said else -1
        if place < 0:
            continue
        at = place + len(said)
        anchors.append({"start_char": place, "end_char": at, "item": item_id})
    return anchors


def covering(found: dict[str, Any] | None, start_char: int, end_char: int) -> list[dict[str, Any]]:
    """The items whose words a passage of the text holds, in text order, each with its layer's kind and anchor."""
    if not found:
        return []
    by_id = {item["id"]: (one, item) for one, item in items(found)}
    held = []
    for span in found.get("text_anchors") or []:
        if span["start_char"] < end_char and span["end_char"] > start_char and span["item"] in by_id:
            one, item = by_id[span["item"]]
            held.append({"start_char": span["start_char"], "end_char": span["end_char"], "item": item["id"],
                         "kind": one["kind"], "anchor": item["anchor"]})
    return held


def extent(anchors: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The stretch of the original several anchors cover: first and last page, first and last moment, and the box when
    they all sit in one box's place."""
    anchors = [a for a in anchors if a]
    pages = [a["page"] for a in anchors if a.get("page") is not None]
    timed = [a for a in anchors if a.get("start_ms") is not None]
    found: dict[str, Any] = {}
    if pages:
        found.update(page=min(pages), page_end=max(pages))
    if timed:
        found.update(start_ms=min(a["start_ms"] for a in timed), end_ms=max(a["end_ms"] for a in timed))
    if len(anchors) == 1:
        found.update({k: anchors[0][k] for k in ("box", "frame_ms") if anchors[0].get(k) is not None})
    return found


# --- checking -----------------------------------------------------------------------------------------------------------

def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _anchor_problem(where: Any) -> str | None:
    if not isinstance(where, dict):
        return "has no place in the file"
    if where.get("whole") is True:
        return None
    timed, page = "start_ms" in where or "end_ms" in where, where.get("page")
    if not (timed or page is not None or where.get("box")):
        return "has no place in the file"
    if page is not None and (not _whole(page) or page < 1):
        return f"names page {page!r}"
    if timed:
        start, end = where.get("start_ms"), where.get("end_ms")
        if not (_whole(start) and _whole(end) and 0 <= start <= end):
            return f"has a time range that does not run forward ({start!r} to {end!r})"
        frame = where.get("frame_ms")
        if frame is not None and not (_whole(frame) and start <= frame <= end):
            return f"was read from a frame outside its time range ({frame!r})"
    box = where.get("box")
    if box is not None:
        if timed and where.get("frame_ms") is None:
            return "has a box with no frame"
        if clean_box(box) is None or not isinstance(box, list) or any(not 0 <= v <= 1 for v in box):
            return f"has a box outside the picture ({box!r})"
    return None


def problems(found: Any, text: str | None = None) -> list[str]:
    """What is wrong with a reading, in words; empty when it can be used."""
    if not isinstance(found, dict) or found.get("format") != FORMAT:
        return ["This is not a reading made by Loupe's reader."]
    if found.get("version") != VERSION:
        return [f"This reading is version {found.get('version')}; this Loupe reads version {VERSION}."]
    wrong: list[str] = []
    if (found.get("file") or {}).get("kind") not in FILE_KINDS:
        wrong.append("The reading does not say what kind of file it is of.")
    if not isinstance(found.get("layers"), list):
        return wrong + ["The reading has no list of layers."]
    ids: set[str] = set()
    cited: list[tuple[str, str]] = []
    for one in found["layers"]:
        name = str((one or {}).get("id") or "a layer with no id") if isinstance(one, dict) else "a layer"
        if not isinstance(one, dict) or not one.get("id"):
            wrong.append(f"{name} cannot be read.")
            continue
        if one["id"] in ids:
            wrong.append(f"Two layers are called {name}.")
        ids.add(one["id"])
        if one.get("kind") not in KINDS:
            wrong.append(f"{name} is of an unknown kind ({one.get('kind')!r}).")
        if one.get("state") not in STATES:
            wrong.append(f"{name} has no state.")
        elif one["state"] != "read" and not one.get("reason"):
            wrong.append(f"{name} does not say why it was not read in full.")
        made = one.get("producer") or {}
        if made.get("made_by") not in ("model", "program") or not made.get("name"):
            wrong.append(f"{name} does not say what made it.")
        for item in one.get("items") or []:
            item_id = str(item.get("id") or "")
            if not item_id or item_id in ids:
                wrong.append(f"{name} has an item with no id of its own ({item_id!r}).")
                continue
            ids.add(item_id)
            fault = _anchor_problem(item.get("anchor"))
            if fault:
                wrong.append(f"{item_id} {fault}.")
            sure = item.get("confidence")
            if sure is not None and not (isinstance(sure, (int, float)) and 0 <= sure <= 1):
                wrong.append(f"{item_id} has a confidence outside 0 to 1 ({sure!r}).")
            kind = one.get("kind")
            if kind in ("ocr", "description", "objects", "speech", "sound", "events", "checks") and not words(kind, item):
                wrong.append(f"{item_id} has no words.")
            if kind == "people":
                if not str(item.get("person") or "").startswith("person "):
                    wrong.append(f"{item_id} names a person; people in a picture are only numbered.")
                for sighting in item.get("sightings") or []:
                    fault = _anchor_problem((sighting or {}).get("anchor"))
                    if fault:
                        wrong.append(f"A sighting in {item_id} {fault}.")
            if kind == "metadata" and (item.get("field") not in METADATA_FIELDS or not item.get("source")):
                wrong.append(f"{item_id} does not name its field and source.")
            for value in item.get("parsed") or []:
                if value.get("type") not in PARSED_TYPES or not (value.get("value") or value.get("unclear")):
                    wrong.append(f"{item_id} has a parsed value with no type or value.")
                elif str(value.get("printed") or "") not in words(kind, item):
                    wrong.append(f"{item_id} has a parsed value that is not in its words ({value.get('printed')!r}).")
            if kind in ("events", "checks"):
                if not item.get("rests_on"):
                    wrong.append(f"{item_id} does not say what it rests on.")
                cited += [(item_id, str(target)) for target in item.get("rests_on") or []]
    for item_id, target in cited:
        if target not in ids:
            wrong.append(f"{item_id} rests on {target}, which is not in this reading.")
    last = 0
    for span in found.get("text_anchors") or []:
        start, end, target = span.get("start_char"), span.get("end_char"), span.get("item")
        if not (_whole(start) and _whole(end) and 0 <= start < end) or (text is not None and end > len(text)):
            wrong.append(f"The text passage of {target} is outside the text.")
        elif start < last:
            wrong.append(f"The text passage of {target} is out of order.")
        else:
            last = start
        if target not in ids:
            wrong.append(f"A text passage names {target}, which is not in this reading.")
    return wrong


def require(found: Any, text: str | None = None) -> dict[str, Any]:
    wrong = problems(found, text)
    if wrong:
        more = f" ({len(wrong) - 3} more faults)" if len(wrong) > 3 else ""
        raise ReadingError(" ".join(wrong[:3]) + more)
    return found
