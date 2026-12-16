"""The reading of one picture, recording or video: its layers, the flat text, and where each item's words are in it.

Two ways in, one shape out:

* ``image`` and ``video`` read the file with the models of this machine (services.local_models) and write the text from
  the layers, so every passage has its place.
* ``attach`` builds the layers from what the other providers' reader has already made, with no further model request, and
  leaves the text exactly as it was. No boxes: that reader gives none.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
from typing import Any

from app.config import settings
from app.pipeline.reading_layers import KEY, events, look, media_facts, ocr_lines, people, scenes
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


# --- this machine's models: a picture --------------------------------------------------------------------------------------

async def image(file_path: str, file_name: str, metadata: dict[str, Any]) -> str:
    """Read a picture; returns its text and puts the reading in ``metadata``. OCR that fails leaves the description, and
    the gap is said; a description that fails fails the file, as before."""
    picture = await asyncio.to_thread(upright, file_path)
    gaps: list[str] = []
    try:
        lines = await asyncio.to_thread(ocr_lines.read_lines, picture)
        ocr = layer("ocr", 1, ocr_lines.ocr_producer(), [_ocr_item(line, {}) for line in lines])
    except Exception as exc:  # noqa: BLE001 - said with the file
        reason = f"The words in the picture could not be read: {_why(exc)}"
        gaps.append(reason)
        ocr = layer("ocr", 1, ocr_lines.ocr_producer(), state="failed", reason=reason)
    seen = await look.look(picture)
    made_by = model_producer(settings.openai_vision_model, look.PROMPT_VERSION, longest_side=look.LONGEST)
    described = layer("description", 1, made_by, [{"anchor": {"whole": True}, "text": seen["description"]}] if seen["description"] else [])
    things = layer("objects", 1, made_by, [_placed(o, {}) for o in seen["objects"]])
    tracks = layer("people", 1, made_by, people.tracks([({"whole": True}, seen["people"])]), notes=[people.NOTE] if seen["people"] else None)
    facts = media_facts.metadata_layer(media_facts.photo_facts(metadata.get("photo_data")), "Pillow")
    facts["producer"] = producer("program", "Loupe photo reader", settings={"reads": "EXIF"})

    text = TextBuilder()
    if gaps:
        text.add("[Not Read]\n" + "\n".join(gaps))
        metadata.update(extraction_incomplete=True, extraction_gaps=gaps)
    _section(text, "Words read from the picture by OCR", ocr["items"], lambda t, i: t.add(i["text"], i["id"]))
    _section(text, f"Description by the image model {settings.openai_vision_model}, {NOT_CONFIRMED}", described["items"],
             lambda t, i: t.add(i["text"], i["id"]))
    _keep(metadata, {"kind": "image", "name": file_name, "width": picture.width, "height": picture.height},
          [ocr, described, things, tracks, facts], text)
    return text.text


def _placed(thing: dict[str, Any], where: dict[str, Any]) -> dict[str, Any]:
    box = thing.get("box")
    return {"anchor": anchor(**where, box=box) if where or box else {"whole": True}, **{k: v for k, v in thing.items() if k != "box"}}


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
    return (" ".join(str(exc).split()) or type(exc).__name__)[:200]


# --- this machine's models: a video -----------------------------------------------------------------------------------------

async def video(file_path: str, file_name: str, metadata: dict[str, Any], hear: Any) -> str:
    """Read a video: its sound (``hear`` is extract_text's audio reader), its scenes, and the frames of each scene.
    Every part that could not be read is a layer that says so and a line at the top of the text."""
    from services import local_models

    gaps: list[str] = []
    found = await asyncio.to_thread(media_facts.probe, file_path)
    duration = int(float(metadata.get("duration_seconds") or 0) * 1000)
    with tempfile.TemporaryDirectory() as folder:
        speech = await _hear(file_path, folder, metadata, hear, gaps)
        scene_layer, frames = await _scenes(file_path, duration, metadata, gaps)
        read = await _frames(file_path, folder, frames, gaps, local_models.LocalModelUnavailable)
    metadata.update(frame_count=len(frames), frames_read=len(read["described"]), frames_failed=len(read["failures"]),
                    frames_with_text=sum(bool(lines) for lines in read["lines"]), frame_provider="local_vision",
                    image_model=settings.openai_vision_model)

    ocr_lines.mark_overlays(read["lines"])
    items = [_ocr_item(line, _where(frame)) for frame, lines in zip(read["read_frames"], read["lines"]) for line in lines]
    unclear = media_facts.check_clocks(items)
    state, reason = read["ocr_state"]
    ocr = layer("ocr", 1, ocr_lines.ocr_producer(), items, state=state, reason=reason,
                notes=[f"{unclear} burned-in clock {'reading does' if unclear == 1 else 'readings do'} not run with the clip and "
                       f"{'is' if unclear == 1 else 'are'} marked unclear."] if unclear else None)
    made_by = model_producer(settings.openai_vision_model, look.PROMPT_VERSION, longest_side=look.LONGEST)
    state, reason = read["look_state"]
    described = layer("description", 1, made_by, [{"anchor": anchor(**_where(f)), "text": s["description"]}
                      for f, s in read["described"] if s["description"]], state=state, reason=reason)
    things = layer("objects", 1, made_by, [_placed(o, _where(f)) for f, s in read["described"] for o in s["objects"]],
                   state=state, reason=reason)
    tracks = people.tracks([(anchor(**_where(f)), s["people"]) for f, s in read["described"]])
    persons = layer("people", 1, made_by, tracks, state=state, reason=reason, notes=[people.NOTE] if tracks else None)
    facts = media_facts.metadata_layer(media_facts.container_facts(found) + media_facts.overlay_facts(ocr), "ffprobe")
    happens = await _events([speech, ocr, described, persons], gaps, local_models.LocalModelUnavailable)

    text = TextBuilder()
    if gaps:
        text.add("[Not Read]\n" + "\n".join(gaps))
        metadata.update(extraction_incomplete=True, extraction_gaps=gaps)
    if speech["items"]:
        text.add(("\n\n" if text.length else "") + "[Audio Transcription]\n")
        write_speech(text, speech)

    def timed(t: TextBuilder, item: dict[str, Any]) -> None:
        t.add(f"[{clock(item['anchor']['start_ms'])}] ").add(item["text"], item["id"])

    _section(text, "Words on screen, read by OCR", ocr["items"], timed)
    model = settings.openai_vision_model
    _section(text, f"What the picture shows, described by the image model {model}, {NOT_CONFIRMED}", described["items"], timed)
    _section(text, f"What happens, put together from the readings above by the model {settings.openai_document_summary_model}, {NOT_CONFIRMED}",
             happens["items"], timed)
    _keep(metadata, {"kind": "video", "name": file_name, "duration_ms": duration, **_size(metadata)},
          [scene_layer, speech, ocr, described, things, persons, facts, happens], text)
    return text.text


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


async def _frames(file_path: str, folder: str, frames: list[dict[str, int]], gaps: list[str], unavailable: type[Exception]) -> dict[str, Any]:
    """OCR and the image model over each frame. ``lines`` runs beside ``read_frames``."""
    read: dict[str, Any] = {"read_frames": [], "lines": [], "described": [], "failures": []}
    ocr_failed: list[str] = []
    look_failed: list[str] = []
    for number, frame in enumerate(frames):
        out = os.path.join(folder, f"frame_{number:04d}.jpg")
        fault = await asyncio.to_thread(scenes.take_frame, file_path, frame["frame_ms"], out)
        if fault:
            read["failures"].append(f"frame not taken: {fault}")
            continue
        picture = await asyncio.to_thread(upright, out)
        lines: list[dict[str, Any]] = []
        try:
            lines = await asyncio.to_thread(ocr_lines.read_lines, picture)
        except Exception as exc:  # noqa: BLE001 - counted and said
            ocr_failed.append(_why(exc))
        read["read_frames"].append(frame)
        read["lines"].append(lines)
        try:
            read["described"].append((frame, await look.look(picture)))
        except unavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - counted and said
            logger.warning("Frame reading failed at %s: %s", clock(frame["frame_ms"]), _why(exc))
            look_failed.append(_why(exc))

    def outcome(failed: list[str], what: str) -> tuple[str, str | None]:
        failed = read["failures"] + failed
        if not frames:
            return "not_run", "No frames could be taken from the video."
        if not failed:
            return "read", None
        reasons = "; ".join(dict.fromkeys(failed))[:400]
        said = f"{len(failed)} of {len(frames)} frames could not be {what}: {reasons}"
        gaps.append(said)
        return ("failed" if len(failed) == len(frames) else "partial"), said

    read["ocr_state"] = outcome(ocr_failed, "read for words")
    read["look_state"] = outcome(look_failed, "described")
    return read


async def _events(layers: list[dict[str, Any]], gaps: list[str], unavailable: type[Exception]) -> dict[str, Any]:
    made_by = model_producer(settings.openai_document_summary_model, events.PROMPT_VERSION)
    if not events.stretches(layers):
        return layer("events", 1, made_by, state="not_run", reason="Nothing was read in this recording to put together.")
    try:
        items, left_out = await events.events(layers)
    except unavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - the readings themselves stand without it
        reason = f"What happens could not be put together: {_why(exc)}"
        gaps.append(reason)
        return layer("events", 1, made_by, state="failed", reason=reason)
    notes = [f"{left_out} of the model's sentences named no reading and {'is' if left_out == 1 else 'are'} left out."] if left_out else None
    return layer("events", 1, made_by, items, notes=notes)


async def recording(file_path: str, file_name: str, metadata: dict[str, Any], text: str) -> None:
    """A sound recording read on this machine: its speech layer, what its container states and what happens in it. The
    text is the transcript as it was written, unchanged: the transcript review works on it."""
    from services import local_models

    _attach_audio(file_path, file_name, metadata, text)
    found = metadata.get(KEY)
    if found:
        speech = next(one for one in found["layers"] if one["kind"] == "speech")
        found["layers"].append(await _events([speech], [], local_models.LocalModelUnavailable))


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
