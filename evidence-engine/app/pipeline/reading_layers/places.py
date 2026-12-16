"""Readings carried through chunks to claims and entities: which second of a recording, or which box of a picture, a
quoted passage was read from; and the values the readers parsed (plates, phone numbers, printed dates) and the people
followed through a video, as entities that point there."""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any

from app.pipeline.reading_layers import KEY
from services.readings.reading_format import covering, items

ALONE = "_unidentified_person"   # an entity that is never joined to another by the machine; its value is its own id
UNIDENTIFIED = "Unidentified person"
MOST_PEOPLE = 12
_PERSON = re.compile(r"^(?:an? )?(?:unidentified |unknown )?person #?\d+$", re.I)
_SPACE = uuid.UUID("6f1d7c0a-52a3-4f0e-9a5f-2f0a0a1f9d11")


def spans(doc: Any, start: int, end: int) -> list[dict[str, Any]]:
    """The items a passage of the document's text holds, with their places, small enough to travel with a chunk."""
    found = doc.metadata.get(KEY)
    if not found:
        return []
    by_id = {item["id"]: item for _, item in items(found)}
    held = []
    for one in covering(found, start, end):
        item, where = by_id[one["item"]], one["anchor"]
        held.append({"start_char": one["start_char"], "end_char": one["end_char"], "item": one["item"], "kind": one["kind"],
                     **{k: where[k] for k in ("start_ms", "end_ms", "frame_ms", "box") if where.get(k) is not None},
                     **{k: item[k] for k in ("parsed", "overlay", "person", "confidence") if item.get(k) is not None}})
    return held


def text_locations(doc: Any) -> list[dict[str, Any]]:
    """Where each item's words stand in the stored text: its moment or its box, and what read it. Word search shows a hit
    with the narrowest of these, and opens there."""
    found = doc.metadata.get(KEY)
    if not found or doc.metadata.get("transcript_turns"):
        return []
    makers = {item["id"]: one["producer"] for one, item in items(found)}
    rows = []
    for held in spans(doc, 0, len(doc.text)):
        row = {"kind": "moment" if held.get("start_ms") is not None else "box", "item": held["item"], "read_as": held["kind"],
               "reader_model": makers[held["item"]]["name"], "start_char": held["start_char"], "end_char": held["end_char"],
               **({"box": held["box"]} if held.get("box") else {})}
        if row["kind"] == "moment":
            start, end = held["start_ms"] // 1000, held["end_ms"] // 1000
            row.update(start_seconds=held["start_ms"] / 1000, end_seconds=held["end_ms"] / 1000,
                       label=_clock(start) if start == end else f"{_clock(start)} to {_clock(end)}")
        elif held.get("box"):
            row["label"] = "In the picture"
        else:
            continue
        rows.append(row)
    return rows


def _clock(seconds: int) -> str:
    return (f"{seconds // 3600}:" if seconds >= 3600 else "") + f"{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def stretch(held: list[dict[str, Any]], turns: list[dict[str, Any]] | None = None) -> dict[str, int]:
    """First and last moment a chunk holds, from its items or from a saved transcript's turns."""
    times = [(h["start_ms"], h["end_ms"]) for h in held if h.get("start_ms") is not None]
    times += [(round(t["start_seconds"] * 1000), round(t["end_seconds"] * 1000)) for t in turns or []]
    return {"start_ms": min(t[0] for t in times), "end_ms": max(t[1] for t in times)} if times else {}


def _place(held: list[dict[str, Any]]) -> dict[str, Any]:
    timed = [h for h in held if h.get("start_ms") is not None]
    place: dict[str, Any] = {"reading_items": [h["item"] for h in held][:20]}
    if timed:
        place.update(start_seconds=min(h["start_ms"] for h in timed) / 1000, end_seconds=max(h["end_ms"] for h in timed) / 1000)
    if len(held) == 1 and held[0].get("box"):
        place["box"] = held[0]["box"]
    return place


def locate(records: list[Any], chunks: list[Any]) -> None:
    """Put the second and the box on each quote's location. A location a transcript has already timed is left as it is."""
    by_index = {chunk.index: chunk for chunk in chunks}
    for record in records:
        chunk = by_index.get(record.source_chunk_index)
        held = (chunk.metadata.get("reading_spans") or []) if chunk else []
        if not held:
            continue
        places = [record.source_location] if record.source_location else []
        places += [f["source_location"] for f in getattr(record, "verified_facts", []) if f.get("source_location")]
        for place in places:
            start, end = place.get("quote_start_char"), place.get("quote_end_char")
            if start is None or end is None or place.get("start_seconds") is not None or place.get("coordinate_space") == "table_chunk":
                continue
            covered = [h for h in held if start < h["end_char"] and end > h["start_char"]]
            if covered:
                place.update(_place(covered))


def entities(found: list[Any], chunks: list[Any], file_name: str) -> list[Any]:
    """``found`` with the parsed values and the people of the readings added. A value read as unclear makes none."""
    from app.pipeline.extract_entities import RawEntity

    made: dict[str, Any] = {}

    def add(key: str, chunk: Any, held: dict[str, Any], quote: str, start: int, **fields: Any) -> None:
        if key in made:
            return
        location = {"source_document_id": chunk.metadata.get("evidence_file_id") or chunk.metadata.get("job_id"), "source_file": file_name,
                    "revision_id": chunk.metadata.get("revision_id"), "chunk_index": chunk.index, "quote_start_char": start,
                    "quote_end_char": start + len(quote), "coordinate_space": "document_text", **_place([held])}
        made[key] = RawEntity(temp_id=f"reading:{location['source_document_id']}:{key}", source_quote=quote, source_chunk_index=chunk.index,
                              source_file=file_name, confidence=float(held.get("confidence") or 0.9),
                              source_location={k: v for k, v in location.items() if v is not None}, **fields)

    timed_clocks: list[tuple[Any, dict[str, Any], dict[str, Any], int]] = []
    people: dict[str, tuple[Any, dict[str, Any]]] = {}
    for chunk in chunks:
        if chunk.is_table:
            continue
        for held in chunk.metadata.get("reading_spans") or []:
            if held["start_char"] < chunk.start_char or held["end_char"] > chunk.end_char:
                continue
            words = chunk.text[held["start_char"] - chunk.start_char:held["end_char"] - chunk.start_char]
            if held["kind"] == "people":
                people.setdefault(held["person"], (chunk, held))
            for value in held.get("parsed") or [] if held["kind"] == "ocr" else []:
                at = words.find(value["printed"])
                if not value.get("value") or at < 0:
                    continue
                start = held["start_char"] + at
                if value["type"] == "plate":
                    add(f"plate:{value['value']}", chunk, held, value["printed"], start, category="Vehicle", specific_type="Vehicle",
                        name=f"Vehicle with plate {value['value']}", properties={"registration_plate": value["value"],
                        "description": f"A vehicle whose number plate is read as {value['value']} in {file_name}."})
                elif value["type"] == "phone":
                    number = value["value"]
                    add(f"phone:{number}", chunk, held, value["printed"], start, category="PhoneNumber", specific_type="Phone number", name=number,
                        properties={**({"number_e164": number} if number.startswith("+") else {}), "description": f"A phone number printed in {file_name}."})
                elif value["type"] in ("date", "datetime"):
                    timed_clocks.append((chunk, held, value, start))
    # A burned-in clock ticks on every still: its first and last readings say when the recording runs
    clocks = [c for c in timed_clocks if c[1].get("overlay")]
    ends = {id(clocks[0][2]): "starts", id(clocks[-1][2]): "ends"} if clocks else {}
    for chunk, held, value, start in timed_clocks:
        if held.get("overlay") and id(value) not in ends:
            continue
        day, _, hour = value["value"].partition("T")
        said = _spoken(day, hour)
        what = f"The clock in the picture {'reads' if len(ends) < 2 else ends[id(value)] + ' at'} {said} in {file_name}" if held.get("overlay") else f"{said} is printed in {file_name}"
        add(f"date:{value['value']}:{held.get('overlay', False)}", chunk, held, value["printed"], start, category="Event", specific_type="Printed date",
            name=what, properties={"event_category": "other", "event_type": "Printed date", "date": day, **({"time": hour[:5]} if hour else {}),
                                   "date_precision": "day", "description": f"{what}. It is the date as printed, not a confirmed date."})
    longest = sorted(people.items(), key=lambda p: p[1][1]["start_ms"] - p[1][1]["end_ms"])[:MOST_PEOPLE]
    for person, (chunk, held) in longest:
        words = chunk.text[held["start_char"] - chunk.start_char:held["end_char"] - chunk.start_char]
        document = chunk.metadata.get("evidence_file_id") or chunk.metadata.get("job_id")
        number = person.rsplit(" ", 1)[-1]
        add(person, chunk, held, words, held["start_char"], category="Person", specific_type="Person, not identified",
            name=f"{UNIDENTIFIED} {number} in {file_name}", properties={
                ALONE: str(uuid.uuid5(_SPACE, f"{document}:{person}")),
                "description": f"A person followed through {file_name} by place and movement. Not identified: nobody has said who this is."})
    if people:
        found = [e for e in found if not (e.category == "Person" and _PERSON.match(e.name.strip()))]
    return found + list(made.values())


def _spoken(day: str, hour: str) -> str:
    when = datetime.fromisoformat(day)
    return f"{when.day} {when:%b %Y}" + (f", {hour}" if hour else "")


def alone(entity: Any) -> str | None:
    """The id an entity must keep: a person the investigator chose, or one nobody has identified. Neither is ever
    joined to another entity by the machine."""
    return entity.properties.get("_transcript_entity_id") or entity.properties.get(ALONE)


def named_unidentified(name: str | None) -> bool:
    return str(name or "").startswith(UNIDENTIFIED + " ")
