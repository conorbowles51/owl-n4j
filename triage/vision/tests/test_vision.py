"""The parts that need no model files: boxes, tracking, the hash and how the service answers."""
import json
import struct
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from loupe_vision import pictures, server, sound, track  # noqa: E402


def scene(words="TAXI"):
    picture = Image.new("RGB", (640, 360), (40, 60, 90))
    draw = ImageDraw.Draw(picture)
    draw.rectangle((100, 80, 300, 300), fill=(200, 180, 40))
    draw.text((400, 100), words, fill="white", font_size=40)
    return picture


def jpeg(picture, quality=90):
    out = BytesIO()
    picture.save(out, format="JPEG", quality=quality)
    return out.getvalue()


def walk(start, step, frames, lost=(), sure=0.9):
    return {n: {"box": [start + step * n, 0.3, start + step * n + 0.08, 0.8], "confidence": sure} for n in range(frames) if n not in lost}


def frames_of(*people, count):
    return [{"ms": n * 200, "people": [p[n] for p in people if n in p]} for n in range(count)]


def test_two_people_walking_apart_are_two_tracks():
    found = track.tracks(frames_of(walk(0.1, 0.01, 20), walk(0.7, -0.005, 20), count=20), 1280, 720)
    assert [len(t) for t in found] == [20, 20]
    assert found[0][0]["box"][0] < 0.2 and found[1][0]["box"][0] > 0.6


def test_a_person_missed_for_a_moment_or_seen_faintly_keeps_their_number():
    person = walk(0.1, 0.01, 20, lost=(8, 9))
    person[12]["confidence"] = 0.2
    found = track.tracks(frames_of(person, count=20), 1280, 720)
    assert len(found) == 1 and len(found[0]) == 18


def test_a_person_back_after_a_long_gap_gets_a_new_number():
    found = track.tracks(frames_of(walk(0.1, 0, 60, lost=range(10, 50)), count=60), 1280, 720)
    assert [len(t) for t in found] == [10, 10]


def test_a_flicker_on_one_frame_is_not_a_person():
    assert track.tracks(frames_of(walk(0.1, 0, 1), count=5), 1280, 720) == []


def test_the_hash_holds_for_a_copy_and_not_for_another_picture():
    def apart(a, b):
        return bin(int(pictures.perceptual_hash(a), 16) ^ int(pictures.perceptual_hash(b), 16)).count("1")

    first = scene()
    copy = Image.open(BytesIO(jpeg(first.resize((320, 180)), 40))).convert("RGB")
    other = Image.fromarray(np.random.default_rng(1).integers(0, 255, (360, 640, 3), dtype=np.uint8))
    assert apart(first, copy) <= 6 < 15 < apart(first, other)


def test_the_surest_box_of_a_heap_is_kept():
    boxes = np.array([[0, 0, 10, 10], [1, 1, 10, 10], [20, 20, 30, 30]], dtype=float)
    assert pictures.best_of_overlapping(boxes, np.array([0.5, 0.9, 0.3])) == [1, 2]


def test_a_plate_is_read_from_the_tallest_line_and_marked_when_unsure(monkeypatch):
    monkeypatch.setattr(pictures, "text", lambda cut: [
        {"text": "VIRGINIA", "confidence": 0.99, "box": [0.2, 0.1, 0.8, 0.25]}, {"text": "abc-1234", "confidence": 0.7, "box": [0.1, 0.3, 0.9, 0.8]}])
    found = pictures.plates(scene(), [{"label": "car", "box": [0, 0, 1, 1]}, {"label": "license plate", "box": [0.2, 0.2, 0.4, 0.3]}])
    assert [(p["value"], p["box"], bool(p.get("unclear"))) for p in found] == [("ABC1234", [0.2, 0.2, 0.4, 0.3], True)]


def test_sound_in_neighbouring_windows_is_one_stretch(monkeypatch):
    import torch

    def model(pieces):
        sure = torch.zeros(len(pieces), 3)
        for n, piece in enumerate(pieces):
            sure[n, 1] = float(piece.abs().max())
        return sure

    monkeypatch.setattr(sound, "_model", lambda: (model, ["a", "Dog", "c"]))
    wave = np.zeros(sound.RATE * 20, dtype=np.float32)
    wave[sound.RATE * 8:sound.RATE * 11] = 0.8
    assert sound.heard(wave) == [{"label": "Dog", "confidence": 0.8, "start_ms": 6000, "end_ms": 14000}]


def test_a_short_sound_the_long_window_misses_is_kept_with_its_own_second(monkeypatch):
    import torch

    def model(pieces):
        sure = torch.zeros(len(pieces), 2)
        sure[:, 0] = 0.6
        sure[:, 1] = (pieces.abs() > 0.5).float().mean(dim=1)     # weak in four seconds, strong in one
        return sure

    monkeypatch.setattr(sound, "_model", lambda: (model, ["Speech", "Glass"]))
    wave = np.full(sound.RATE * 10, 0.1, dtype=np.float32)
    wave[int(sound.RATE * 5):int(sound.RATE * 5.5)] = 0.9
    speech, glass = sound.heard(wave)
    assert (speech["label"], speech["start_ms"], speech["end_ms"]) == ("Speech", 0, 10000)
    assert (glass["label"], glass["start_ms"], glass["end_ms"], glass["confidence"]) == ("Glass", 4500, 6000, 0.5)


@pytest.fixture
def address(monkeypatch):
    monkeypatch.setenv("VISION_WEIGHTS", "/nowhere")
    web = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{web.server_port}"
    web.shutdown()


def ask(url, body=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=60) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def test_a_reader_whose_files_are_missing_says_so_and_the_others_answer(address):
    code, found = ask(f"{address}/image?readers=people,hash", jpeg(scene()))
    assert code == 200 and (found["width"], found["height"]) == (640, 360)
    assert found["readers"]["people"]["state"] == "not_run" and "not installed" in found["readers"]["people"]["reason"]
    assert len(found["readers"]["hash"]["items"][0]) == 16
    code, state = ask(f"{address}/health")
    assert code == 200 and state["ready"] is False and state["readers"]["tracks"]["ready"] is True


def test_what_cannot_be_read_is_refused_in_words(address):
    assert ask(f"{address}/image", b"not a picture")[0] == 400
    assert ask(f"{address}/image?readers=faces", jpeg(scene())) == (400, {"error": "Unknown readers: faces."})
    assert ask(f"{address}/people", struct.pack(">I", 900) + b"short")[0] == 400
    assert ask(f"{address}/nothing", b"")[0] == 404
