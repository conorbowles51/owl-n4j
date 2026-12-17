"""The reading of one picture, recording or video: its layers, the flat text, and where each item's words are in it.

Two ways in, one shape out:

* ``image`` and ``video`` read the file with the models of this machine (services.local_models) and write the text from
  the layers, so every passage has its place.
* ``attach`` builds the layers from what the other providers' reader has already made, with no further model request, and
  leaves the text exactly as it was. No boxes: that reader gives none.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import tempfile
from typing import Any

from app.config import settings
from app.pipeline.reading_layers import KEY, checks, events, look, media_facts, ocr_lines, places, scenes, specialists
from app.utils.text_sanitize import sanitize_text
from services.readings.parsed_values import parse
from services.readings.reading_format import (
    TextBuilder, anchor, find_anchors, layer, problems, producer, reading)

logger = logging.getLogger(__name__)

NOT_CONFIRMED = "not confirmed by a person"
NO_SPEAKERS = "Speakers are not told apart."
_SENTENCE_END = re.compile(r"[.?!…][\"')\]]?$")
SPEECH_LINE_CHARS = 400
SPEECH_GAP_MS = 2000


def clock(ms: int) -> str:
    seconds = int(ms) // 1000
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60:02d}:{rest % 60:02d}"


def _local():
    """services.local_models when this installation runs its own models, else None."""
    try:
        from services import local_models
    except ImportError:
        return None
    return local_models if local_models.enabled() else None


def model_producer(name: str, prompt_version: str | None = None, **more: Any) -> dict[str, Any]:
    local, digest, set_to = _local(), None, dict(more)
    if local:
        if name == local.speech_label():
            digest = local.config()["speech"].get("sha256")
        else:
            record = local.run_record(name)
            digest = record.get("model_digest")
            set_to.update(temperature=record["temperature"], seed=record["seed"])
    return producer("model", name, digest=digest, prompt_version=prompt_version, settings=set_to)


def _size(metadata: dict[str, Any]) -> dict[str, int]:
    return {k: int(metadata[k]) for k in ("width", "height") if metadata.get(k)}


def upright(path: str) -> Any:
    from PIL import Image, ImageOps

    with Image.open(path) as img:
        return ImageOps.exif_transpose(img).convert("RGB")


# --- layers shared by every way in ---------------------------------------------------------------------------------------

def speech_layer(segments: list[dict[str, Any]], model: str, *, state: str = "read", reason: str | None = None,
                 language: str | None = None) -> dict[str, Any]:
    """Segments (start, end in seconds, text, speaker) as they came. Speakers are numbered in the order they speak."""
    numbers: dict[str, str] = {}
    unnamed = {"", "unknown", "not_identified", "none"}
    items = []
    for segment in segments or []:
        text = sanitize_text(str(segment.get("text") or "")).strip()
        if not text:
            continue
        who = str(segment.get("speaker") or "").strip()
        speaker = None if who.casefold() in unnamed or who.endswith("unknown") else numbers.setdefault(who, f"speaker {len(numbers) + 1}")
        start = float(segment.get("start") or 0) * 1000
        items.append({"anchor": anchor(start_ms=start, end_ms=float(segment.get("end") or 0) * 1000), "speaker": speaker, "text": text,
                      **({"speaker_id": who} if speaker else {}), **({"language": language} if language else {})})
    return layer("speech", 1, model_producer(model), items, state=state, reason=reason,
                 notes=[NO_SPEAKERS] if items and not numbers else None)


def write_speech(text: TextBuilder, speech: dict[str, Any]) -> None:
    """The words a sentence or so to a line, each line led by its time, each segment joined to its item."""
    line_start = None
    written = ""
    last: dict[str, Any] | None = None
    for item in speech["items"]:
        new = (last is None or item.get("speaker") != last.get("speaker") or _SENTENCE_END.search(last["text"])
               or len(written) > SPEECH_LINE_CHARS or item["anchor"]["start_ms"] - last["anchor"]["end_ms"] > SPEECH_GAP_MS)
        if new:
            line_start = item["anchor"]["start_ms"]
            text.add(("\n" if last else "") + f"[{clock(line_start)}] " + (f"{item['speaker'].capitalize()}: " if item.get("speaker") else ""))
            written = ""
        else:
            text.add(" ")
        text.add(item["text"], item["id"])
        written += item["text"]
        last = item


def _ocr_item(line: dict[str, Any], where: dict[str, Any]) -> dict[str, Any]:
    box = line.get("box")
    rest = {k: v for k, v in line.items() if k != "box"}
    return {"anchor": anchor(**where, box=box) if where or box else {"whole": True}, **rest}


# --- this machine's models: one picture or still --------------------------------------------------------------------------

def _encoded(picture: Any) -> bytes:
    out = io.BytesIO()
    picture.save(out, format="JPEG", quality=95, subsampling=0)
    return out.getvalue()


async def _print_in(picture: Any, where: dict[str, Any], answer: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(printed lines, {state, reason}) from the text reader, or from Tesseract where that reader is not set up."""
    if specialists.enabled():
        return specialists.text_items(answer, where, picture.size), answer
    try:
        lines = await asyncio.to_thread(ocr_lines.read_lines, picture)
    except Exception as exc:  # noqa: BLE001 - said with the file
        return [], {"state": "failed", "reason": f"The words in the picture could not be read: {_why(exc)}"}
    return [_ocr_item(line, where) for line in lines], {"state": "read", "reason": None}


async def _print_maker() -> dict[str, Any]:
    return await specialists.made_by("text") if specialists.enabled() else ocr_lines.ocr_producer()


async def _cuts(picture: Any, lines: list[dict[str, Any]]) -> tuple[list[tuple[dict[str, Any], str]], str | None]:
    try:
        return await look.read_cuts(picture, lines), None
    except _unavailable():
        raise
    except Exception as exc:  # noqa: BLE001 - the text reader's lines stand without a second look
        return [], f"The second look at unsure lines could not be made: {_why(exc)}"


def _unavailable() -> type[Exception]:
    from services import local_models

    return local_models.LocalModelUnavailable


def _second_look(number: int, pairs: list[tuple[dict[str, Any], str]], faults: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The image model's readings of unsure lines as their own OCR layer, and where they differ."""
    items = []
    pairs, aside = look.not_in_the_picture(pairs)
    for first, words in pairs:
        values = parse(words)
        items.append({"anchor": dict(first["anchor"]), "text": words, "reads_again": first["id"], **({"parsed": values} if values else {})})
    made = model_producer(settings.openai_vision_model, look.CUTS_VERSION, lines_less_sure_than=look.UNSURE)
    one = layer("ocr", number, made, items, state="partial" if faults else "read", reason="; ".join(dict.fromkeys(faults))[:400] or None,
                notes=["Left out, being the image model's own instruction or a count of its answers and not words in the picture: "
                       + "; ".join(dict.fromkeys(aside))[:400]] if aside else None)
    return one, checks.lines_read_twice([(first, second) for (first, _), second in zip(pairs, one["items"])])


async def image(file_path: str, file_name: str, metadata: dict[str, Any]) -> str:
    """Read a picture; returns its text and puts the reading in ``metadata``. A reader that fails leaves the others, and
    the gap is said; a description that fails fails the file, as before."""
    picture = await asyncio.to_thread(upright, file_path)
    seen = await look.look(picture)
    body = await asyncio.to_thread(_encoded, picture)
    answers = await specialists.picture(body, ["text", "people", "vector", "hash"])
    lines, print_state = await _print_in(picture, {}, answers["text"])
    await _sift(seen, lines)
    looked_for = await _labels(seen["things"])
    answers.update(await specialists.picture(body, ["objects", "plates"], looked_for))
    ocr = layer("ocr", 1, await _print_maker(), lines, state=print_state["state"], reason=print_state.get("reason"))
    plates = _one("ocr", 2, await specialists.made_by("plates"), answers["plates"], specialists.plate_items(answers["plates"], {}))
    pairs, fault = await _cuts(picture, ocr["items"])
    again, differ = _second_look(3, pairs, [fault] if fault else [])
    described = layer("description", 1, model_producer(settings.openai_vision_model, look.PROMPT_VERSION, longest_side=look.LONGEST),
                      [{"anchor": {"whole": True}, "text": seen["description"]}] if seen["description"] else [], notes=_left_out([seen]))
    things = _one("objects", 1, await specialists.made_by("objects", least_confidence=answers["objects"].get("least"), looked_for=looked_for),
                  answers["objects"], specialists.object_items(answers["objects"], {}))
    persons = _one("people", 1, await specialists.made_by("people"), answers["people"], [
        {"anchor": anchor(box=p["box"]), "person": f"person {n}", "confidence": p["confidence"], "sightings": []}
        for n, p in enumerate(answers["people"]["items"], 1)])
    vector = _one("embedding", 1, await specialists.made_by("vector"), answers["vector"], specialists.vector_items(answers, {}))
    facts = media_facts.metadata_layer(media_facts.photo_facts(metadata.get("photo_data")), "Pillow")
    facts["producer"] = producer("program", "Loupe photo reader", settings={"reads": "EXIF"})
    traces = await asyncio.to_thread(media_facts.exiftool_layer, file_path, 2)
    found = {thing["label"] for thing in things["items"]}
    flags = checks.checks_layer(
        checks.clocks_apart(ocr["items"], facts["items"]), differ, checks.edited(traces["items"]),
        checks.things_not_found([(thing, described["items"][0], found) for thing in seen["things"]])
        if described["items"] and things["state"] == "read" else [])

    layers = [ocr, plates, again, described, things, persons, vector, facts, traces, flags]
    text = TextBuilder()
    _say_gaps(text, metadata, layers, [])
    _section(text, PRINT_HEADING, ocr["items"] + plates["items"], _line)
    _section(text, f"The same lines read again by the image model {settings.openai_vision_model}, {NOT_CONFIRMED}", _new_words(again), _line)
    _section(text, f"Description by the image model {settings.openai_vision_model}, {NOT_CONFIRMED}", described["items"], _line)
    _section(text, OBJECTS_HEADING, _once_each(things["items"]), lambda t, i: t.add(i["label"], i["id"]))
    if persons["items"]:
        text.add(("\n\n" if text.length else "") + f"[People found in the picture, not identified: {len(persons['items'])}]")
    _keep(metadata, {"kind": "image", "name": file_name, "width": picture.width, "height": picture.height}, layers, text)
    return text.text


PRINT_HEADING = "Words read from the picture by OCR"
OBJECTS_HEADING = f"Objects found by the object reader, {NOT_CONFIRMED}"
SOUNDS_HEADING = f"Sounds heard, named by the sound reader, {NOT_CONFIRMED}"
TEXT_OBJECT_LEAST = 0.35    # surer than this, or an object stays in its layer and out of the searched text
PLAIN_SOUNDS = {"Speech", "Music", "Silence", "Inside, small room", "Inside, large room or hall", "Inside, public space",
                "Outside, urban or manmade", "Outside, rural or natural", "Narration, monologue", "Conversation", "Male speech, man speaking",
                "Female speech, woman speaking", "Noise", "White noise", "Static", "Hum"}


def _line(text: TextBuilder, item: dict[str, Any]) -> None:
    text.add(item["text"], item["id"])


async def _sift(seen: dict[str, Any], lines: list[dict[str, Any]]) -> None:
    """Take out of what the image model names the words it only read in the picture: asked for as objects they crowd out the
    real ones ("total" was drawn over a whole receipt), and each would be told as a difference. An object on the object
    reader's standing list always stays: a gun under a sign that says GUN is still named."""
    printed = " ".join(line["text"] for line in lines)
    standing = await _standing()
    seen["printed"] = [t for t in seen["things"] if t not in standing and look.only_printed(t, printed)]
    seen["things"] = [t for t in seen["things"] if t not in seen["printed"]]


def _left_out(seen: list[dict[str, Any]]) -> list[str] | None:
    """What the image model said that is not kept as a finding, in its own words, for the layer's notes."""
    words = list(dict.fromkeys(w for one in seen for w in one.get("left_out") or []))
    printed = list(dict.fromkeys(t for one in seen for t in one.get("printed") or []))
    notes = [f"Left out of the description, a list of what the picture does not show: {w[:400]}" for w in words]
    if printed:
        notes.append("Named by the image model as objects, and not looked for, being printed words or scenery: " + ", ".join(printed) + ".")
    return notes or None


async def _standing() -> list[str]:
    if not specialists.enabled():
        return []
    try:
        return (await specialists.health()).get("labels") or []
    except specialists.VisionError:
        return []


async def _labels(named: list[str]) -> list[str]:
    """What the object reader is asked for: its standing list, then whatever the image model named."""
    return list(dict.fromkeys([*await _standing(), *named])) if specialists.enabled() else []


def _one(kind: str, number: int, made: dict[str, Any], answer: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    return layer(kind, number, made, items, state=answer["state"], reason=answer.get("reason"))


def _new_words(again: dict[str, Any]) -> list[dict[str, Any]]:
    return again["items"]


def _once_each(things: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The surest of each label, sure enough to be searched."""
    best: dict[str, dict[str, Any]] = {}
    for thing in things:
        if thing["confidence"] >= TEXT_OBJECT_LEAST and thing["confidence"] > best.get(thing["label"], {}).get("confidence", 0):
            best[thing["label"]] = thing
    return list(best.values())


def _say_gaps(text: TextBuilder, metadata: dict[str, Any], layers: list[dict[str, Any]], gaps: list[str]) -> None:
    """What was not read, at the top of the text and on the file. A reader not set up on this machine, and one with
    nothing to work on, is said in its layer only."""
    said = list(dict.fromkeys([*gaps, *(one["reason"] for one in layers if one["state"] in ("failed", "partial") and one.get("reason"))]))
    if said:
        text.add("[Not Read]\n" + "\n".join(said))
        metadata.update(extraction_incomplete=True, extraction_gaps=said)


def _section(text: TextBuilder, heading: str, items: list[dict[str, Any]], write: Any) -> None:
    if not items:
        return
    text.add(("\n\n" if text.length else "") + f"[{heading}]")
    for item in items:
        text.add("\n")
        write(text, item)


def _keep(metadata: dict[str, Any], file: dict[str, Any], layers: list[dict[str, Any]], text: TextBuilder) -> None:
    found = reading(file, layers, text.anchors)
    wrong = problems(found, text.text)
    if wrong:  # a fault in this code, never a reason to lose the text
        logger.error("The reading of %s is not kept: %s", file.get("name"), "; ".join(wrong[:5]))
        metadata["reading_fault"] = wrong[:5]
        return
    metadata[KEY] = found


def _why(exc: BaseException) -> str:
    if "timeout" in type(exc).__name__.lower() or "timed out" in str(exc).lower():
        return "the model did not answer in the time allowed"
    return (" ".join(str(exc).split()) or type(exc).__name__)[:200]


# --- this machine's models: a video -----------------------------------------------------------------------------------------

async def video(file_path: str, file_name: str, metadata: dict[str, Any], hear: Any) -> str:
    """Read a video: its sound (``hear`` is extract_text's audio reader), its scenes, its stills and who moves through it.
    Every part that could not be read is a layer that says so and a line at the top of the text."""
    gaps: list[str] = []
    probed = await asyncio.to_thread(media_facts.probe, file_path)
    duration = int(float(metadata.get("duration_seconds") or 0) * 1000)
    with tempfile.TemporaryDirectory() as folder:
        speech = await _hear(file_path, folder, metadata, hear, gaps)
        scene_layer, frames = await _scenes(file_path, duration, metadata, gaps)
        read = await _stills(file_path, folder, frames)
    sounds = await specialists.sounds(file_path) if metadata.get("has_audio") else \
        layer("sound", 1, await _maker("sound"), state="not_run", reason="The video has no sound.")
    persons = await specialists.people(file_path, duration, metadata.get("width") or 0, metadata.get("height") or 0) if frames else \
        layer("people", 1, await _maker("people"), state="not_run", reason="No frames could be taken from the video.")
    stills = read["stills"]
    described_at = [s for s in stills if s.get("seen")]
    metadata.update(frame_count=len(frames), frames_read=len(stills), frames_failed=len(read["not_taken"]),
                    frames_with_text=sum(bool(s["lines"]) for s in stills), frame_provider="local_vision",
                    image_model=settings.openai_vision_model)

    ocr_lines.mark_overlays([s["lines"] for s in stills])
    items = ocr_lines.joined_over_time([s["lines"] for s in stills])
    unclear = media_facts.check_clocks(items)
    state, reason = _gathered(read, [s["print"] for s in stills], "read for words")
    ocr = layer("ocr", 1, await _print_maker(), items, state=state, reason=reason,
                notes=[f"{unclear} burned-in clock {'reading does' if unclear == 1 else 'readings do'} not run with the clip and "
                       f"{'is' if unclear == 1 else 'are'} marked unclear."] if unclear else None)

    async def of(kind: str, number: int, reader: str, build: Any, **set_to: Any) -> dict[str, Any]:
        state, reason = _gathered(read, [s["answers"][reader] for s in stills], "read for " + WHAT[reader])
        return layer(kind, number, await _maker(reader, **set_to), [i for s in stills for i in build(s)], state=state, reason=reason)

    plates = await of("ocr", 2, "plates", lambda s: specialists.plate_items(s["answers"]["plates"], s["where"]))
    plates["items"] = _renumbered(plates["id"], ocr_lines.joined_over_time([[i for i in plates["items"] if i["anchor"]["frame_ms"] == s["where"]["frame_ms"]] for s in stills]))
    again, differ = _second_look(3, [(line, words) for line, words in _kept_pairs(stills, ocr["items"])], [s["cut_fault"] for s in stills if s.get("cut_fault")])
    state, reason = _gathered(read, [s["look"] for s in stills if s.get("look")], "described")
    described = layer("description", 1, model_producer(settings.openai_vision_model, look.PROMPT_VERSION, longest_side=look.LONGEST),
                      [{"anchor": anchor(**{**s["where"], "end_ms": s["until"]}), "text": s["seen"]["description"]}
                       for s in described_at if s["seen"]["description"]], state=state, reason=reason,
                      notes=([f"{len(described_at)} of {len(stills)} stills are described: one for each time the picture changes, and at least one a minute."]
                             if len(described_at) < len(stills) else []) + (_left_out([s["seen"] for s in described_at]) or []) or None)
    things = await of("objects", 1, "objects", lambda s: specialists.object_items(s["answers"]["objects"], s["where"]))
    vectors = await of("embedding", 1, "vector", lambda s: specialists.vector_items(s["answers"], s["where"]))
    facts = media_facts.metadata_layer(media_facts.container_facts(probed) + media_facts.overlay_facts(ocr), "ffprobe")
    traces = await asyncio.to_thread(media_facts.exiftool_layer, file_path, 2)
    happens = await _events([speech, sounds, ocr, plates, described, persons], gaps, _unavailable())

    found = {s["where"]["frame_ms"]: {i["label"] for i in s["answers"]["objects"]["items"]} for s in stills}
    told = {i["anchor"]["frame_ms"]: i for i in described["items"]}
    flags = checks.checks_layer(
        checks.clocks_apart(ocr["items"], facts["items"], duration), differ, checks.edited(traces["items"]),
        checks.things_not_found([(thing, told[s["where"]["frame_ms"]], found[s["where"]["frame_ms"]]) for s in described_at
                                 if s["where"]["frame_ms"] in told and s["answers"]["objects"]["state"] == "read" for thing in s["seen"]["things"]]))

    layers = [scene_layer, speech, sounds, ocr, plates, again, described, things, persons, vectors, facts, traces, flags, happens]
    text = TextBuilder()
    _say_gaps(text, metadata, layers, gaps)
    if speech["items"]:
        text.add(("\n\n" if text.length else "") + "[Audio Transcription]\n")
        write_speech(text, speech)
    model = settings.openai_vision_model

    def timed(t: TextBuilder, item: dict[str, Any]) -> None:
        t.add(f"[{clock(item['anchor']['start_ms'])}] ").add(item.get("text") or item["label"], item["id"])

    _section(text, "Words on screen, read by OCR", _without_every_tick(ocr["items"], scene_layer["items"]) + plates["items"], timed)
    _section(text, f"The same lines read again by the image model {model}, {NOT_CONFIRMED}", _new_words(again), timed)
    _section(text, f"What the picture shows, described by the image model {model}, {NOT_CONFIRMED}", described["items"], timed)
    _section(text, OBJECTS_HEADING, _when_first_seen(things["items"], settings.reading_still_every_seconds * 1000), timed)
    _people(text, persons["items"])
    _section(text, SOUNDS_HEADING, [i for i in sounds["items"] if i["label"] not in PLAIN_SOUNDS], timed)
    _section(text, f"What happens, put together from the readings above by the model {settings.openai_document_summary_model}, {NOT_CONFIRMED}",
             happens["items"], timed)
    _keep(metadata, {"kind": "video", "name": file_name, "duration_ms": duration, **_size(metadata)}, layers, text)
    return text.text


def _people(text: TextBuilder, found: list[dict[str, Any]]) -> None:
    """Those in the picture longest, each on a line that joins to their track. The rest are counted."""
    longest = sorted(found, key=lambda p: p["anchor"]["start_ms"] - p["anchor"]["end_ms"])[:places.MOST_PEOPLE]
    shown = [p for p in found if any(p is one for one in longest)]
    _section(text, "People followed through the picture by place and movement. Nobody is identified", shown, lambda t, p: t.add(
        f"[{clock(p['anchor']['start_ms'])}] {places.UNIDENTIFIED} {p['person'].rsplit(' ', 1)[-1]}, in the picture until {clock(p['anchor']['end_ms'])}", p["id"]))
    if len(found) > len(shown):
        text.add(f"\n{len(found) - len(shown)} more were in the picture for a shorter time.")


WHAT = {"plates": "number plates", "objects": "objects", "vector": "image search"}
OVERLAY_EVERY_MS = 60_000


async def _maker(reader: str, **set_to: Any) -> dict[str, Any]:
    """Who made a layer, also when the service is away: then the layer itself says it was not read."""
    try:
        return await specialists.made_by(reader, **set_to)
    except specialists.VisionError:
        return producer("program", "Loupe readers", settings={"reader": reader})


def _gathered(read: dict[str, Any], answers: list[dict[str, Any]], what: str) -> tuple[str, str | None]:
    """(state, reason) of one reader over the stills, with those that could not be taken."""
    if not read["stills"] and not read["not_taken"]:
        return "not_run", "No frames could be taken from the video."
    bad = [a.get("reason") or "no reason given" for a in answers if a["state"] != "read"] + read["not_taken"]
    total = len(answers) + len(read["not_taken"])
    if not bad:
        return "read", None
    reasons = "; ".join(dict.fromkeys(bad))[:400]
    if len(bad) == total and answers and not read["not_taken"] and {a["state"] for a in answers} == {"not_run"}:
        return "not_run", reasons
    return ("failed" if len(bad) == total else "partial"), f"{len(bad)} of {total} frames could not be {what}: {reasons}"


def _renumbered(layer_id: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**item, "id": f"{layer_id}:{n}"} for n, item in enumerate(items, 1)]


def _kept_pairs(stills: list[dict[str, Any]], kept: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    """The lines read twice, as they stand in the OCR layer (a line on several stills is one item there)."""
    pairs = []
    for still in stills:
        for line, words in still.get("cuts") or []:
            item = next((i for i in kept if i["text"] == line["text"] and i["anchor"]["start_ms"] <= line["anchor"]["start_ms"] < max(i["anchor"]["end_ms"], i["anchor"]["start_ms"] + 1)), None)
            if item and not any(item is first for first, _ in pairs):
                pairs.append((item, words))
    return pairs


def _without_every_tick(items: list[dict[str, Any]], scene_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The lines written in the text. A burned-in clock changes on every still: it is written at the start of each scene and
    once a minute, and every reading of it stays in its layer."""
    starts = {scene["anchor"]["start_ms"] for scene in scene_items}
    written, last = [], None
    for item in items:
        at = item["anchor"]["start_ms"]
        ticks = item.get("overlay") and any(v["type"] in ("datetime", "time") for v in item.get("parsed") or [])
        if ticks and last is not None and at not in starts and at - last < OVERLAY_EVERY_MS and item is not items[-1]:
            continue
        last = at if ticks else last
        written.append(item)
    return written


def _when_first_seen(things: list[dict[str, Any]], every_ms: int) -> list[dict[str, Any]]:
    """An object on one still after another is written once, where it comes into the picture."""
    written, last = [], {}
    for thing in things:
        if thing["confidence"] < TEXT_OBJECT_LEAST:
            continue
        at = thing["anchor"]["start_ms"]
        if thing["label"] not in last or at - last[thing["label"]] > 2 * every_ms:
            written.append(thing)
        last[thing["label"]] = thing["anchor"]["end_ms"]
    return written


def _where(frame: dict[str, int]) -> dict[str, int]:
    return {"start_ms": frame["start_ms"], "end_ms": frame["end_ms"], "frame_ms": frame["frame_ms"]}


async def _hear(file_path: str, folder: str, metadata: dict[str, Any], hear: Any, gaps: list[str]) -> dict[str, Any]:
    from app.pipeline.extract_text import _extract_audio_track
    from services import local_models

    model = settings.openai_transcription_model
    if not metadata.get("has_audio"):
        metadata["transcription_status"] = "no_audio_track"
        return speech_layer([], model, state="not_run", reason="The video has no sound.")
    sound = await asyncio.to_thread(_extract_audio_track, file_path, folder)
    reason = "the audio track could not be extracted"
    if sound:
        try:
            heard = await hear(sound)
        except local_models.LocalModelUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - said with the file
            logger.warning("Video audio transcription failed: %s", _why(exc))
            reason = _why(exc)
        else:
            segments = heard.metadata.get("transcription_segments") or []
            metadata["transcription_model"] = heard.metadata.get("transcription_model")
            if heard.text.strip():
                metadata.update(has_transcription=True, transcription=heard.text, transcription_status="transcribed",
                                audio_segments=segments, transcription_segments=segments)
                if not segments:
                    segments = [{"start": 0, "end": metadata.get("duration_seconds") or 0, "text": heard.text}]
                return speech_layer(segments, model, language=heard.metadata.get("transcription_language"))
            metadata["transcription_status"] = "no_speech"
            return speech_layer([], model)
    metadata.update(transcription_status="failed", transcription_error=reason)
    gaps.append(f"The audio track could not be transcribed: {reason}")
    return speech_layer([], model, state="failed", reason=gaps[-1])


async def _scenes(file_path: str, duration: int, metadata: dict[str, Any], gaps: list[str]) -> tuple[dict[str, Any], list[dict[str, int]]]:
    """The scenes layer and the frames to read. Without scene changes the whole clip is one scene."""
    limit = scenes.limits()
    made_by = producer("program", "ffmpeg", version=media_facts.program_version("ffmpeg"), settings={
        "scene_change": scenes.SCENE_CHANGE, "frame_every_s": limit["every_ms"] // 1000, "most_frames": limit["limit"]})
    if duration <= 0 or not metadata.get("width"):
        reason = "No frames could be taken from the video: its length is not known" if metadata.get("width") else \
            "No frames could be taken from the video: it has no picture"
        gaps.append(reason)
        metadata["frame_extraction_error"] = reason
        return layer("scenes", 1, made_by, state="failed", reason=reason), []
    state, reason, changes = "read", None, []
    try:
        changes = await asyncio.to_thread(scenes.cuts, file_path, duration // 1000 + 600)
    except scenes.SceneError as exc:
        state, reason = "failed", str(exc)
        gaps.append(reason)
    stretches = scenes.scenes(changes, duration)
    frames, total = scenes.frames_to_read(stretches, limit["every_ms"], limit["limit"])
    notes = None
    if total > len(frames):
        said = (f"{len(frames)} frames were read of the {total} this video's scenes call for, spread over its whole length.")
        notes = [said]
        metadata["frames_wanted"] = total
        gaps.append(said)
    keyframes = {}
    for frame in frames:
        keyframes.setdefault(frame["scene"], frame["frame_ms"])
    items = [] if state == "failed" else [
        {"anchor": anchor(start_ms=start, end_ms=end, frame_ms=keyframes.get(number, start + (scenes.AFTER_CUT_MS if number > 1 else 0))),
         "number": number} for number, (start, end) in enumerate(stretches, 1)]
    return layer("scenes", 1, made_by, items, state=state, reason=reason, notes=notes), frames


async def _stills(file_path: str, folder: str, frames: list[dict[str, int]]) -> dict[str, Any]:
    """Every still read by every picture reader. The image model describes a still when the picture has changed since the
    last one it described (by the perceptual hash), and at least once a minute: a camera on an empty yard is looked at
    all the way through and not described seven hundred times."""
    not_taken: list[str] = []
    turn = asyncio.Semaphore(3)
    unavailable = _unavailable()

    async def open_still(number: int, frame: dict[str, int]) -> dict[str, Any] | None:
        out = os.path.join(folder, f"frame_{number:05d}.jpg")
        fault = await asyncio.to_thread(scenes.take_frame, file_path, frame["frame_ms"], out)
        if fault:
            not_taken.append(f"frame not taken: {fault}")
            return None
        return {"where": _where(frame), "path": out, "scene": frame["scene"]}

    async def first_read(still: dict[str, Any]) -> None:
        with open(still["path"], "rb") as handle:
            body = handle.read()
        still["answers"] = await specialists.picture(body, ["text", "vector", "hash"])
        picture = await asyncio.to_thread(upright, still["path"])
        still["lines"], still["print"] = await _print_in(picture, still["where"], still["answers"]["text"])

    async def second_read(still: dict[str, Any]) -> None:
        picture = await asyncio.to_thread(upright, still["path"])
        named: list[str] = []
        if still["describe"]:
            try:
                still["seen"] = await look.look(picture)
                await _sift(still["seen"], still["lines"])
                still["look"] = {"state": "read"}
                named = still["seen"]["things"]
            except unavailable:
                raise
            except Exception as exc:  # noqa: BLE001 - counted and said
                logger.warning("A still could not be described at %s: %s", clock(still["where"]["frame_ms"]), _why(exc))
                still["look"] = {"state": "failed", "reason": _why(exc)}
            if still["lines"]:
                still["cuts"], still["cut_fault"] = await _cuts(picture, still["lines"])
        with open(still["path"], "rb") as handle:
            still["answers"].update(await specialists.picture(handle.read(), ["objects", "plates"], await _labels(named)))

    async def each(work: Any, stills: list[dict[str, Any]]) -> None:
        async def one(still: dict[str, Any]) -> None:
            async with turn:
                await work(still)
        await asyncio.gather(*(one(still) for still in stills))

    stills = [s for s in [await open_still(n, f) for n, f in enumerate(frames)] if s]
    await each(first_read, stills)
    last: dict[str, Any] | None = None
    described = 0
    for still in stills:
        print_now = (still["answers"]["hash"]["items"] or [None])[0]
        changed = (last is None or still["scene"] != last["scene"] or still["where"]["start_ms"] - last["where"]["start_ms"] >= DESCRIBE_EVERY_MS
                   or print_now is None or scenes.bits_apart(print_now, last["print_then"]) > SAME_PICTURE_BITS)
        still["describe"] = changed and described < settings.reading_most_descriptions
        if still["describe"]:
            described += 1
            last = {"scene": still["scene"], "where": still["where"], "print_then": print_now}
    starts = [s["where"]["start_ms"] for s in stills if s["describe"]] + [stills[-1]["where"]["end_ms"] if stills else 0]
    for still in stills:
        if still["describe"]:
            still["until"] = next(at for at in starts if at > still["where"]["start_ms"]) if starts[-1] > still["where"]["start_ms"] else still["where"]["end_ms"]
    await each(second_read, stills)
    return {"stills": stills, "not_taken": not_taken}


DESCRIBE_EVERY_MS = 60_000
SAME_PICTURE_BITS = 8


async def _events(layers: list[dict[str, Any]], gaps: list[str], unavailable: type[Exception]) -> dict[str, Any]:
    made_by = model_producer(settings.openai_document_summary_model, events.PROMPT_VERSION)
    if not events.stretches(layers):
        return layer("events", 1, made_by, state="not_run", reason="Nothing was read in this recording to put together.")
    try:
        items, left_out, repeated = await events.events(layers)
    except unavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - the readings themselves stand without it
        reason = f"What happens could not be put together: {_why(exc)}"
        gaps.append(reason)
        return layer("events", 1, made_by, state="failed", reason=reason)
    notes = [f"{left_out} of the model's sentences {'is' if left_out == 1 else 'are'} left out: no reading bears out what they say."] if left_out else None
    if repeated:
        notes = [*(notes or []), f"{repeated} of the model's sentences only said one reading over again and {'is' if repeated == 1 else 'are'} left out."]
    return layer("events", 1, made_by, items, notes=notes)


async def recording(file_path: str, file_name: str, metadata: dict[str, Any], text: str) -> None:
    """A sound recording read on this machine: its speech layer, what its container states and what happens in it. The
    text is the transcript as it was written, unchanged: the transcript review works on it."""
    from services import local_models

    if metadata.get(KEY) or not settings.reading_layers_enabled:
        return
    _attach_audio(file_path, file_name, metadata, text)
    found = metadata.get(KEY)
    if found:
        speech = next(one for one in found["layers"] if one["kind"] == "speech")
        sounds = await specialists.sounds(file_path)
        found["layers"] += [sounds, await _events([speech, sounds], [], local_models.LocalModelUnavailable)]


# --- layers from what another provider's reader made -----------------------------------------------------------------------

def _attach_audio(file_path: str, file_name: str, metadata: dict[str, Any], text: str) -> None:
    duration = int(float(metadata.get("duration_seconds") or 0) * 1000)
    speech = speech_layer(metadata.get("transcription_segments") or [], metadata.get("transcription_model") or settings.openai_transcription_model,
                          language=metadata.get("transcription_language"))
    if not speech["items"] and text.strip():
        speech.update(state="partial", reason="The words were written down without their times.")
    facts = media_facts.metadata_layer(media_facts.container_facts(media_facts.probe(file_path)), "ffprobe")
    _keep_beside(metadata, {"kind": "audio", "name": file_name, "duration_ms": duration}, [speech, facts], text,
                 [(i["id"], i["text"]) for i in speech["items"]])


def _attach_image(file_path: str, file_name: str, metadata: dict[str, Any], text: str) -> None:
    facts = media_facts.metadata_layer(media_facts.photo_facts(metadata.get("photo_data")), "Pillow")
    facts["producer"] = producer("program", "Loupe photo reader", settings={"reads": "EXIF"})
    if metadata.get("image_provider") == "tesseract":
        items = []
        for line in (line.strip() for line in text.splitlines()):
            if line:
                values = parse(line)
                items.append({"anchor": {"whole": True}, "text": line, **({"parsed": values} if values else {})})
        read = layer("ocr", 1, producer("program", "tesseract", version=media_facts.program_version("tesseract"),
                                        settings={"language": settings.tesseract_lang}), items)
    else:
        read = layer("description", 1, model_producer(metadata.get("image_model") or settings.openai_vision_model),
                     [{"anchor": {"whole": True}, "text": text.strip()}] if text.strip() else [])
    _keep_beside(metadata, {"kind": "image", "name": file_name, **_size(metadata)}, [read, facts], text,
                 [(i["id"], i["text"]) for i in read["items"]])


def _attach_video(file_path: str, file_name: str, metadata: dict[str, Any], text: str) -> None:
    duration = int(float(metadata.get("duration_seconds") or 0) * 1000)
    status, reason = metadata.get("transcription_status"), metadata.get("transcription_error")
    heard = metadata.get("transcription_model") or settings.openai_transcription_model
    if status in ("transcribed", "no_speech"):
        speech = speech_layer(metadata.get("audio_segments") or [], heard)
        if status == "transcribed" and not speech["items"]:
            speech.update(state="partial", reason="The words were written down without their times.")
    else:
        speech = speech_layer([], heard, state="failed" if status == "failed" else "not_run",
                              reason=f"The audio track could not be transcribed: {reason}" if status == "failed" else "The video has no sound.")
    frames = metadata.get("frames") or []
    starts = [_seconds(f["time"]) * 1000 for f in frames]
    items = []
    for n, frame in enumerate(frames):
        end = starts[n + 1] if n + 1 < len(starts) else max(duration, starts[n])
        items.append({"anchor": anchor(start_ms=starts[n], end_ms=end, frame_ms=starts[n]), "text": sanitize_text(frame["text"]).strip()})
    failed = int(metadata.get("frames_failed") or 0)
    state = "partial" if failed else "read"
    said = f"{failed} of {metadata.get('frame_count')} frames could not be read: {metadata.get('frame_failure_reasons')}" if failed else None
    if metadata.get("frame_extraction_error"):
        state, said = "failed", f"No frames could be taken from the video: {metadata['frame_extraction_error']}"
    if metadata.get("frame_provider") == "tesseract":
        seen = layer("ocr", 1, producer("program", "tesseract", version=media_facts.program_version("tesseract"),
                                        settings={"language": settings.tesseract_lang}), items, state=state, reason=said)
    else:
        seen = layer("description", 1, model_producer(metadata.get("image_model") or settings.openai_vision_model), items, state=state, reason=said)
    facts = media_facts.metadata_layer(media_facts.container_facts(media_facts.probe(file_path)), "ffprobe")
    _keep_beside(metadata, {"kind": "video", "name": file_name, "duration_ms": duration, **_size(metadata)}, [speech, seen, facts], text,
                 [(i["id"], i["text"]) for i in speech["items"]] + [(i["id"], i["text"]) for i in seen["items"]])


def _seconds(printed: str) -> int:
    total = 0
    for part in str(printed).split(":"):
        total = total * 60 + int(part)
    return total


def _keep_beside(metadata: dict[str, Any], file: dict[str, Any], layers: list[dict[str, Any]], text: str, said: list[tuple[str, str]]) -> None:
    found = TextBuilder()
    found.parts, found.length, found.anchors = [text], len(text), find_anchors(text, said)
    _keep(metadata, file, layers, found)


def attach(file_path: str, file_name: str, metadata: dict[str, Any], text: str) -> None:
    """Add the layers to a picture, recording or video another provider's reader has read. The text is not touched, and a
    fault here costs the layers only."""
    if metadata.get(KEY) or not settings.reading_layers_enabled:
        return
    make = {"audio": _attach_audio, "image": _attach_image, "video": _attach_video}.get(str(metadata.get("file_type")))
    if make is None:
        return
    try:
        make(file_path, file_name, metadata, text)
    except Exception:  # noqa: BLE001 - the text and the job stand without the layers
        logger.exception("The layers of %s could not be made", file_name)


__all__ = ["attach", "image", "recording", "speech_layer", "video", "write_speech"]
