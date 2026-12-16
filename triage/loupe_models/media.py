"""Pictures, pages, frames and sound, prepared for a model. Reads the run's own copies, never an evidence image."""
from __future__ import annotations

import io
import json
import re
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass


class MediaError(RuntimeError):
    """The file cannot be shown or played. The text is shown to a person."""


def _run(cmd: list[str], timeout: int = 1800) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as error:
        raise MediaError(f"{cmd[0]} took longer than {timeout // 60} minutes.") from error


def picture(source: Path | bytes, side: int) -> bytes:
    """A JPEG no longer than ``side``, turned the way the camera was held."""
    try:
        with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), image)
            image = image.convert("RGB")
            image.thumbnail((side, side), Image.LANCZOS)
            if min(image.size) < 56:       # the vision models refuse very thin pictures
                canvas = Image.new("RGB", (max(56, image.width), max(56, image.height)), "white")
                canvas.paste(image, (0, 0))
                image = canvas
            out = io.BytesIO()
            image.save(out, "JPEG", quality=90)
            return out.getvalue()
    except Exception as error:
        raise MediaError(f"The picture could not be opened: {error}") from error


def page_count(pdf: Path) -> int:
    found = re.search(rb"^Pages:\s+(\d+)", _run(["pdfinfo", str(pdf)], 120).stdout, re.M)
    if not found:
        raise MediaError("The PDF could not be opened.")
    return int(found.group(1))


def page(pdf: Path, number: int, side: int) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        done = _run(["pdftoppm", "-f", str(number), "-l", str(number), "-scale-to", str(side), "-jpeg", "-singlefile",
                     str(pdf), f"{tmp}/p"], 300)
        file = Path(tmp, "p.jpg")
        if done.returncode or not file.exists():
            raise MediaError(f"Page {number} could not be drawn.")
        return file.read_bytes()


def probe(path: Path) -> dict:
    done = _run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)], 300)
    try:
        data = json.loads(done.stdout or b"{}")
    except ValueError:
        data = {}
    if not data.get("streams"):
        raise MediaError("The file could not be played: " + (done.stderr.decode("utf-8", "replace").strip()[-200:] or "no streams"))
    kinds = [s.get("codec_type") for s in data["streams"]]
    return {"seconds": float((data.get("format") or {}).get("duration") or 0), "sound": "audio" in kinds,
            "picture": "video" in kinds}


def wav(path: Path) -> bytes:
    """16 kHz mono, the form whisper.cpp reads."""
    with tempfile.TemporaryDirectory() as tmp:
        done = _run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-map_metadata", "-1",
                     "-fflags", "+bitexact", "-c:a", "pcm_s16le", f"{tmp}/a.wav"])
        file = Path(tmp, "a.wav")
        if done.returncode or not file.exists():
            raise MediaError("The sound could not be read: " + done.stderr.decode("utf-8", "replace").strip()[-200:])
        return file.read_bytes()


def frame_times(path: Path, seconds: float, change: float, every: float, limit: int) -> tuple[list[int], int]:
    """(milliseconds to take, how many there were before the limit). A frame at each scene change and at least one
    every ``every`` seconds. Over the limit, they are thinned evenly, so the whole video stays covered."""
    done = _run(["ffmpeg", "-v", "info", "-i", str(path), "-an", "-vf", f"select='gt(scene,{change})',showinfo", "-f", "null", "-"])
    cuts = [float(m) for m in re.findall(rb"pts_time:([0-9.]+)", done.stderr)]
    wanted, last = [], None
    grid = [i * every for i in range(int(seconds // every) + 1)]
    for t in sorted({round(x, 3) for x in [0.0, *grid, *(c + 0.2 for c in cuts)] if x <= max(0.0, seconds - 0.1)}):
        if last is None or t - last >= 1.0:
            wanted.append(int(t * 1000))
            last = t
    total = len(wanted)
    if total > limit:
        wanted = [wanted[round(i * (total - 1) / max(1, limit - 1))] for i in range(limit)]
    return wanted, total


def frame(path: Path, ms: int) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        _run(["ffmpeg", "-v", "error", "-ss", f"{ms / 1000:.3f}", "-i", str(path), "-frames:v", "1", "-q:v", "2", f"{tmp}/f.jpg"], 600)
        file = Path(tmp, "f.jpg")
        if not file.exists():
            raise MediaError(f"No frame at {ms / 1000:.1f} seconds.")
        return file.read_bytes()
