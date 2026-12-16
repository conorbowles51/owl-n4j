"""The picture and sound readers of the ``vision`` service on this machine (triage/vision): what is asked of it, and its
answers as items. Each reader writes its own layer; a reader that cannot run is a layer that says why."""
from __future__ import annotations

import asyncio
import json
import struct
import subprocess
from collections.abc import Iterator
from typing import Any

import httpx

from app.config import settings
from app.pipeline.reading_layers.ocr_lines import joined_lines
from services.readings.reading_format import anchor, layer, producer

NOT_INSTALLED = "The picture and sound readers are not set up on this machine."
PEOPLE_NOTE = ("A number is one person followed from frame to frame by place and movement. Nobody is identified. A person who "
               "leaves the picture and comes back gets a new number.")
SOUND_RATE = 32_000
SOUND_PIECE_S = 600
TRACK_WIDTH = 640
MOST_SIGHTINGS = 600     # a person is kept with: enough to draw the box as the video plays
TRACK_BATCH = 16
_health: dict[str, Any] = {}


class VisionError(RuntimeError):
    """The service could not answer. The text is shown to a person."""


def enabled() -> bool:
    return bool(settings.loupe_readers_url)


async def _ask(path: str, body: bytes | None = None) -> dict[str, Any]:
    where = settings.loupe_readers_url.rstrip("/") + path
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(settings.loupe_readers_timeout, connect=10), trust_env=False) as client:
            reply = await (client.get(where) if body is None else client.post(where, content=body))
        found = reply.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise VisionError(f"The picture and sound readers did not answer: {str(exc) or type(exc).__name__}") from exc
    if reply.status_code != 200:
        raise VisionError(str(found.get("error") or f"The picture and sound readers answered with error {reply.status_code}."))
    return found


async def health() -> dict[str, Any]:
    """Which model each reader uses, asked once for the life of this process."""
    if not _health:
        _health.update(await _ask("/health"))
    return _health


async def made_by(reader: str, **set_to: Any) -> dict[str, Any]:
    if not enabled():
        return producer("program", "Loupe readers", settings={"reader": reader})
    one = (await health())["readers"][reader]
    kind = "program" if reader in ("hash", "tracks") else "model"
    return producer(kind, one["model"], digest=one.get("digest"), settings={"device": _health.get("device"), **set_to})


def _failure(exc: Exception) -> dict[str, Any]:
    return {"state": "failed", "reason": str(exc)[:300], "items": []}


async def picture(body: bytes, readers: list[str], labels: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """{reader: {state, reason, items}} for one picture. The service being away is every reader failing, in words."""
    if not enabled():
        return {name: {"state": "not_run", "reason": NOT_INSTALLED, "items": []} for name in readers}
    query = httpx.QueryParams({"readers": ",".join(readers), **({"labels": ",".join(labels)} if labels else {})})
    try:
        return (await _ask(f"/image?{query}", body))["readers"]
    except VisionError as exc:
        return {name: _failure(exc) for name in readers}


# --- their answers as items --------------------------------------------------------------------------------------------------

def _placed(where: dict[str, Any], box: list[float] | None) -> dict[str, Any]:
    return anchor(**where, box=box) if where or box else {"whole": True}


def text_items(found: dict[str, Any], where: dict[str, Any], size: tuple[int, int]) -> list[dict[str, Any]]:
    return [{"anchor": _placed(where, line.get("box")), **{k: v for k, v in line.items() if k != "box"}}
            for line in joined_lines(found["items"], *size)]


def plate_items(found: dict[str, Any], where: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for plate in found["items"]:
        value = {"type": "plate", "printed": plate["text"]}
        value.update({"unclear": True, "why": plate["unclear"]} if plate.get("unclear") else {"value": plate["value"]})
        items.append({"anchor": _placed(where, plate.get("box")), "text": plate["text"], "confidence": plate["confidence"], "parsed": [value]})
    return items


def object_items(found: dict[str, Any], where: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"anchor": _placed(where, thing.get("box")), "label": thing["label"], "confidence": thing["confidence"]} for thing in found["items"]]


def vector_items(found: dict[str, dict[str, Any]], where: dict[str, Any]) -> list[dict[str, Any]]:
    if not found["vector"]["items"]:
        return []
    return [{"anchor": _placed(where, None), "vector": found["vector"]["items"][0],
             **({"phash": found["hash"]["items"][0]} if found["hash"]["items"] else {})}]


def gathered(answers: list[dict[str, Any]], of: str) -> tuple[str, str | None]:
    """(state, reason) of one reader over many pictures."""
    bad = [a for a in answers if a["state"] != "read"]
    if not bad:
        return "read", None
    reasons = "; ".join(dict.fromkeys(a.get("reason") or "no reason given" for a in bad))[:400]
    if len(bad) == len(answers):
        return bad[0]["state"], reasons
    return "partial", f"{len(bad)} of {len(answers)} {of} were not read: {reasons}"


# --- people followed through a video -------------------------------------------------------------------------------------------

def moving_frames(path: str, per_second: float) -> Iterator[bytes]:
    """The video as JPEGs, ``per_second`` of them, small: enough to follow people by place and movement."""
    run = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", path, "-an", "-sn", "-vf",
                            f"fps={per_second:g},scale='min({TRACK_WIDTH},iw)':-2", "-c:v", "mjpeg", "-q:v", "4", "-f", "image2pipe", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        held = b""
        while chunk := run.stdout.read(1 << 16):
            held += chunk
            while (end := held.find(b"\xff\xd9\xff\xd8")) >= 0:
                yield held[:end + 2]
                held = held[end + 2:]
        if held:
            yield held
        if run.wait(timeout=60) != 0:
            raise VisionError("The video could not be read to its end.")
    finally:
        if run.poll() is None:
            run.kill()
            run.wait()


async def people(path: str, duration_ms: int, width: int, height: int) -> dict[str, Any]:
    """The people layer of a video: RT-DETR on several frames a second, joined by ByteTrack."""
    if not enabled():
        return layer("people", 1, await made_by("people"), state="not_run", reason=NOT_INSTALLED)
    wanted = settings.reading_people_frames_per_second
    per_second, fewer = wanted, []
    try:
        if (await health()).get("device") == "cpu" and settings.reading_people_frames_per_second_without_card < wanted:
            per_second = settings.reading_people_frames_per_second_without_card
            fewer = [f"Read without a graphics card: {per_second:g} frames a second were looked at, not {wanted:g}, so people are followed less surely."]
    except VisionError:
        pass  # said below, when the reader is asked
    if (most := settings.reading_people_most_frames / max(1.0, duration_ms / 1000)) < per_second:
        per_second = most
        fewer = [f"The video is long: {per_second:.2f} frames a second were looked at, not {wanted:g}, so people are followed less surely."]
    frames: list[dict[str, Any]] = []
    reason = None
    found = producer("program", "Loupe readers")
    try:
        found = await made_by("people", joined_by="ByteTrack", frames_per_second=round(per_second, 3))
        source = moving_frames(path, per_second)
        while batch := await asyncio.to_thread(lambda: [f for _, f in zip(range(TRACK_BATCH), source)]):
            answer = await _ask("/people", b"".join(struct.pack(">I", len(f)) + f for f in batch))
            if answer["state"] != "read":
                raise VisionError(answer["reason"])
            for seen in answer["items"]:
                frames.append({"ms": round(len(frames) * 1000 / per_second), "people": seen})
    except VisionError as exc:
        reason = str(exc)
        if not frames:
            return layer("people", 1, found, state="failed", reason=reason)
        reason = f"People were followed only up to {frames[-1]['ms'] // 1000} seconds: {reason}"
    if not frames:
        return layer("people", 1, found, state="failed", reason="No frames could be taken from the video.")
    try:
        tracks = await _ask("/tracks", json.dumps({"width": width or 1280, "height": height or 720, "frames": frames}).encode())
        if tracks["state"] != "read":
            raise VisionError(tracks["reason"])
    except VisionError as exc:
        return layer("people", 1, found, state="failed", reason=str(exc))
    step = 1000 / per_second
    items = []
    for number, track in enumerate(tracks["items"], 1):
        kept = track if len(track) <= MOST_SIGHTINGS else [track[round(n * (len(track) - 1) / (MOST_SIGHTINGS - 1))] for n in range(MOST_SIGHTINGS)]
        last = min(duration_ms or track[-1]["ms"] + step, track[-1]["ms"] + step)
        items.append({"anchor": anchor(start_ms=track[0]["ms"], end_ms=max(last, track[-1]["ms"])), "person": f"person {number}",
                      "confidence": round(sum(s["confidence"] for s in track) / len(track), 3),
                      "sightings": [{"anchor": anchor(start_ms=s["ms"], end_ms=s["ms"] + step, frame_ms=s["ms"], box=s["box"])} for s in kept]})
    return layer("people", 1, found, items, state="partial" if reason else "read", reason=reason, notes=[*([PEOPLE_NOTE] if items else []), *fewer] or None)


# --- sounds ----------------------------------------------------------------------------------------------------------------------

async def sounds(path: str) -> dict[str, Any]:
    """The sound layer of a recording, ten minutes at a time."""
    if not enabled():
        return layer("sound", 1, await made_by("sound"), state="not_run", reason=NOT_INSTALLED)
    items: list[dict[str, Any]] = []
    reason, at, found = None, 0, producer("program", "Loupe readers")
    run = subprocess.Popen(["ffmpeg", "-nostdin", "-loglevel", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SOUND_RATE),
                            "-f", "s16le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        found = await made_by("sound")
        size = SOUND_PIECE_S * SOUND_RATE * 2
        while piece := await asyncio.to_thread(run.stdout.read, size):
            answer = await _ask("/sound", piece)
            if answer["state"] != "read":
                raise VisionError(answer["reason"])
            for heard in answer["items"]:
                start, end = heard["start_ms"] + at, heard["end_ms"] + at
                before = next((i for i in items if i["label"] == heard["label"] and i["anchor"]["end_ms"] >= start), None) if at else None
                if before:  # it goes on across the cut between two pieces
                    before["anchor"]["end_ms"] = max(end, before["anchor"]["end_ms"])
                    before["confidence"] = max(before["confidence"], heard["confidence"])
                else:
                    items.append({"anchor": anchor(start_ms=start, end_ms=end), "label": heard["label"], "confidence": heard["confidence"]})
            at += SOUND_PIECE_S * 1000
        if await asyncio.to_thread(run.wait) != 0:
            reason = "The sound could not be read to its end."
    except VisionError as exc:
        reason = str(exc)
    finally:
        if run.poll() is None:
            run.kill()
            run.wait()
    state = "read" if not reason else "partial" if at else "failed"
    return layer("sound", 1, found, items, state=state, reason=reason)
