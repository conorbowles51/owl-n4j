"""The picture and sound readers as one small service on this machine. It keeps nothing: a file comes in, a reading goes
out. It answers on the address it is given and never calls out.

    GET  /health                                      the device, and each reader with its model and whether it can run
    POST /image?readers=text,objects,...&labels=a,b   a picture's bytes: {width, height, readers: {name: {state, items}}}
    POST /people                                      frames, each as 4 bytes of length (big-endian) and a JPEG: who is where
    POST /tracks      {"width","height","frames"}     the people found, followed from frame to frame
    POST /sound                                       16-bit little-endian samples, 32,000 a second, one channel
    POST /words       {"text"}                        words as a vector, to search pictures by
    POST /bench?seconds=20                            pictures an hour for each reader, measured on a made picture
"""
from __future__ import annotations

import io
import json
import logging
import os
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image

from loupe_vision import pictures, sound, track
from loupe_vision.device import ReaderUnavailable, device, locked, weights

log = logging.getLogger("loupe_vision")
MOST_BYTES = int(os.getenv("VISION_MOST_BYTES", str(256 * 1024 * 1024)))
Image.MAX_IMAGE_PIXELS = 200_000_000
READERS = {  # reader: (model as its makers name it, the file that is the model)
    "text": ("PP-OCRv6 medium", "ppocr/rec.onnx"), "objects": ("owlv2-base-patch16-ensemble", "owlv2/model.safetensors"),
    "plates": ("owlv2-base-patch16-ensemble and PP-OCRv6 medium", "ppocr/rec.onnx"), "people": ("rtdetr_r50vd", "rtdetr/model.safetensors"),
    "vector": ("siglip-so400m-patch14-384", "siglip/model.safetensors"), "hash": ("perceptual hash, 64 bits", None),
    "sound": ("PANNs CNN14", "panns/Cnn14.pth"), "tracks": ("ByteTrack", None)}
_one_at_a_time = threading.Lock()


class BadRequest(ValueError):
    pass


def opened(body: bytes) -> Image.Image:
    try:
        return Image.open(io.BytesIO(body)).convert("RGB")
    except Exception as exc:  # noqa: BLE001 - whatever a damaged picture raises
        raise BadRequest(f"This is not a picture that can be opened: {str(exc)[:200]}") from exc


def outcome(read: Callable[[], list]) -> dict[str, Any]:
    """A reader's items, or why it has none. One reader that fails does not cost the others."""
    began = time.monotonic()
    try:
        with _one_at_a_time:
            found = read()
        return {"state": "read", "items": found, "ms": round((time.monotonic() - began) * 1000)}
    except ReaderUnavailable as exc:
        return {"state": "not_run", "reason": str(exc), "items": []}
    except Exception as exc:  # noqa: BLE001 - said with the reading
        log.exception("a reader failed")
        return {"state": "failed", "reason": (" ".join(str(exc).split()) or type(exc).__name__)[:300], "items": []}


def image(body: bytes, asked: list[str], labels: list[str] | None) -> dict[str, Any]:
    unknown = [name for name in asked if name not in ("text", "objects", "plates", "people", "vector", "hash")]
    if unknown:
        raise BadRequest(f"Unknown readers: {', '.join(unknown)}.")
    picture = opened(body)
    looked_for = labels or pictures.standing_labels()
    if "plates" in asked and pictures.PLATE not in looked_for:
        looked_for = [*looked_for, pictures.PLATE]
    found: dict[str, Any] = {}
    things = outcome(lambda: pictures.objects(picture, looked_for)) if {"objects", "plates"} & set(asked) else None
    if "text" in asked:
        found["text"] = outcome(lambda: pictures.text(picture))
    if "objects" in asked:
        found["objects"] = {**things, "labels": looked_for, "least": pictures.OBJECT_LEAST}
    if "plates" in asked:
        found["plates"] = outcome(lambda: pictures.plates(picture, things["items"])) if things["state"] == "read" else dict(things)
    if "people" in asked:
        found["people"] = outcome(lambda: pictures.people([picture])[0])
    if "vector" in asked:
        found["vector"] = outcome(lambda: [pictures.picture_vector(picture)])
    if "hash" in asked:
        found["hash"] = outcome(lambda: [pictures.perceptual_hash(picture)])
    return {"width": picture.width, "height": picture.height, "readers": found}


def frames(body: bytes) -> list[Image.Image]:
    found, at = [], 0
    while at < len(body):
        if at + 4 > len(body):
            raise BadRequest("The last frame is cut off.")
        size = struct.unpack(">I", body[at:at + 4])[0]
        if at + 4 + size > len(body):
            raise BadRequest("The last frame is cut off.")
        found.append(opened(body[at + 4:at + 4 + size]))
        at += 4 + size
    return found


def health() -> dict[str, Any]:
    sums, readers = locked(), {}
    for name, (model, file) in READERS.items():
        one: dict[str, Any] = {"model": model, "digest": sums.get(file) if file else None, "ready": True}
        try:
            if file:
                weights(*file.split("/"))
        except ReaderUnavailable as exc:
            one.update(ready=False, reason=str(exc))
        readers[name] = one
    return {"device": device(), "labels": pictures.standing_labels(), "readers": readers, "ready": all(one["ready"] for one in readers.values())}


def bench(seconds: float) -> dict[str, Any]:
    """Each reader alone for ``seconds``, after one run that loads it. A made picture: shapes and printed words."""
    from PIL import ImageDraw

    picture = Image.new("RGB", (1280, 720), (90, 110, 130))
    draw = ImageDraw.Draw(picture)
    draw.rectangle((300, 300, 800, 600), fill=(170, 30, 30))
    for line in range(8):
        draw.text((40, 30 + 28 * line), f"2026-01-0{line + 1} 12:3{line}:00 TOTAL {line}4.50", fill="white", font_size=22)
    labels = pictures.standing_labels()
    wave = np.sin(np.arange(sound.RATE * 60) * 0.05).astype(np.float32) * 0.3
    work = {"text": lambda: pictures.text(picture), "objects": lambda: pictures.objects(picture, labels),
            "people": lambda: pictures.people([picture] * 8), "vector": lambda: pictures.picture_vector(picture),
            "hash": lambda: pictures.perceptual_hash(picture), "sound": lambda: sound.heard(wave)}
    each = {"people": 8}
    found = {}
    for name, run in work.items():
        try:
            run()
            count, began = 0, time.monotonic()
            while time.monotonic() - began < seconds or not count:
                run()
                count += each.get(name, 1)
            took = time.monotonic() - began
            found[name] = {"minutes_of_sound_per_hour" if name == "sound" else "pictures_per_hour": round(count / took * 3600)}
        except Exception as exc:  # noqa: BLE001 - the report says which reader cannot run
            found[name] = {"reason": str(exc)[:300]}
    return {"device": device(), "readers": found}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, form: str, *args: Any) -> None:
        log.info(form, *args)

    def answer(self, code: int, found: dict[str, Any]) -> None:
        body = json.dumps(found).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - the library's name
        if urlparse(self.path).path != "/health":
            return self.answer(404, {"error": "No such address."})
        try:
            self.answer(200, health())
        except ReaderUnavailable as exc:
            self.answer(503, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        size = int(self.headers.get("Content-Length") or 0)
        if size > MOST_BYTES:
            self.close_connection = True
            return self.answer(413, {"error": f"The most this takes at once is {MOST_BYTES // 2**20} MB."})
        body = self.rfile.read(size)
        where = urlparse(self.path)
        asked = {k: v[0] for k, v in parse_qs(where.query).items()}

        def listed(key: str) -> list[str]:
            return [one.strip() for one in asked.get(key, "").split(",") if one.strip()]

        try:
            if where.path == "/image":
                found = image(body, listed("readers") or ["text", "objects", "plates", "people", "vector", "hash"], listed("labels"))
            elif where.path == "/people":
                shown = frames(body)
                found = outcome(lambda: pictures.people(shown, pictures.TRACK_LEAST) if shown else [])
            elif where.path == "/tracks":
                given = json.loads(body)
                found = outcome(lambda: track.tracks(given["frames"], int(given["width"]), int(given["height"])))
            elif where.path == "/sound":
                wave = np.frombuffer(body[:len(body) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
                found = outcome(lambda: sound.heard(wave))
            elif where.path == "/words":
                given = json.loads(body)
                found = outcome(lambda: [pictures.words_vector(str(given["text"])[:500])])
            elif where.path == "/bench":
                with _one_at_a_time:
                    found = bench(min(300.0, float(asked.get("seconds", 20))))
            else:
                return self.answer(404, {"error": "No such address."})
        except (BadRequest, KeyError, ValueError) as exc:
            return self.answer(400, {"error": str(exc)[:300]})
        self.answer(200, found)


def main() -> None:
    logging.basicConfig(level=os.getenv("VISION_LOG", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
    import torch

    torch.set_num_threads(int(os.getenv("VISION_THREADS", "4")))
    address = (os.getenv("VISION_HOST", "0.0.0.0"), int(os.getenv("VISION_PORT", "11520")))
    log.info("reading on %s at %s:%s", device(), *address)
    ThreadingHTTPServer(address, Handler).serve_forever()


if __name__ == "__main__":
    main()
