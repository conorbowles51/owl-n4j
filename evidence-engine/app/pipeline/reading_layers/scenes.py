"""Where a video's picture changes, and which frames are read. The video is only read; frames are copies."""
from __future__ import annotations

import os
import re
import subprocess
from typing import Any

from app.config import settings

# ffmpeg's scene score (0 to 1) above which the picture has changed. tr-models measured 0.30 on the test clips.
SCENE_CHANGE = 0.30
SHORTEST_MS = 1000
AFTER_CUT_MS = 200   # the first frame after a cut may still be a blend of both


class SceneError(RuntimeError):
    """The scenes could not be found. The text is shown to a person."""


def cuts(path: str, timeout: int) -> list[int]:
    """Milliseconds at which the picture changes."""
    try:
        done = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", path, "-an", "-sn", "-vf",
                               f"scale=320:-2,select='gt(scene,{SCENE_CHANGE})',showinfo", "-f", "null", "-"],
                              capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise SceneError(f"Looking for scene changes ran past {timeout // 60} minutes.") from exc
    if done.returncode != 0:
        raise SceneError("Scene changes could not be looked for: "
                         + (done.stderr.decode("utf-8", "replace").strip().splitlines() or ["ffmpeg failed"])[-1][:200])
    return [int(float(m) * 1000) for m in re.findall(rb"pts_time:([0-9.]+)", done.stderr)]


def scenes(changes: list[int], duration_ms: int) -> list[tuple[int, int]]:
    """(start, end) of each scene, covering the whole clip. A change within a second of the last belongs to it."""
    starts = [0]
    for at in sorted(changes):
        if at - starts[-1] >= SHORTEST_MS and duration_ms - at >= SHORTEST_MS // 2:
            starts.append(at)
    return [(start, end) for start, end in zip(starts, [*starts[1:], duration_ms])]


def frames_to_read(found: list[tuple[int, int]], every_ms: int, limit: int) -> tuple[list[dict[str, int]], int]:
    """(frames, how many there would be with no limit). One at the start of each scene and one every ``every_ms``
    inside a long one; each frame stands for the stretch up to the next. Over the limit the frames are thinned evenly, so
    the whole clip stays covered, each scene's first frame before the rest."""
    wanted: list[tuple[int, int, bool]] = []
    for number, (start, end) in enumerate(found, 1):
        at, first = start, True
        while at < end:
            wanted.append((at, number, first))
            first, at = False, at + every_ms
            if end - at < every_ms // 4:
                break
    total = len(wanted)
    if total > limit:
        leading = [w for w in wanted if w[2]]
        rest = [w for w in wanted if not w[2]]
        room = limit - len(leading)
        kept = _thin(leading, limit) if room <= 0 else leading + _thin(rest, room)
        wanted = sorted(kept)
    last = found[-1][1] if found else 0
    frames = []
    for n, (at, number, first) in enumerate(wanted):
        end = wanted[n + 1][0] if n + 1 < len(wanted) else last
        frame = min(at + (AFTER_CUT_MS if first and number > 1 else 0), max(at, end - 1))
        frames.append({"start_ms": at, "end_ms": max(end, at), "frame_ms": frame, "scene": number})
    return frames, total


def _thin(items: list, room: int) -> list:
    if room <= 0 or not items:
        return []
    if len(items) <= room:
        return items
    return [items[round(i * (len(items) - 1) / max(1, room - 1))] for i in range(room)]


def take_frame(path: str, ms: int, out: str) -> str | None:
    """Write the frame at ``ms`` as a JPEG. Returns why it could not be taken, or None."""
    try:
        done = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{ms / 1000:.3f}", "-i", path,
                               "-frames:v", "1", "-q:v", "2", out], capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        return "taking the frame ran past 120 s"
    if done.returncode == 0 and os.path.exists(out) and os.path.getsize(out):
        return None
    return done.stderr.decode("utf-8", "replace").strip()[:200] or "ffmpeg wrote no picture at this time"


def bits_apart(one: str | None, other: str | None) -> int:
    """How far two perceptual hashes are apart, of 64 bits."""
    return (int(one, 16) ^ int(other, 16)).bit_count() if one and other else 64


def limits() -> dict[str, Any]:
    return {"every_ms": max(1, int(settings.reading_still_every_seconds)) * 1000, "limit": max(1, int(settings.reading_most_stills))}
