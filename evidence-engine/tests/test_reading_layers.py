"""The layers of a reading: each item keeps its place in the file, what was not read is said, and the text other
providers' reader writes is not touched."""
import asyncio
import json

import pytest

from app.pipeline import extract_text as reader
from app.pipeline.reading_layers import assemble, events, look, media_facts, ocr_lines, people, scenes
from services.readings.reading_format import covering, items, problems


# --- scenes and frames

def test_scenes_cover_the_whole_clip_and_close_changes_are_one():
    assert scenes.scenes([5000, 5400, 12000], 20000) == [(0, 5000), (5000, 12000), (12000, 20000)]
    assert scenes.scenes([], 20000) == [(0, 20000)]


def test_each_frame_stands_for_the_stretch_up_to_the_next():
    frames, total = scenes.frames_to_read([(0, 5000), (5000, 65000)], 30000, 50)
    assert total == len(frames) == 3
    assert [(f["start_ms"], f["end_ms"], f["scene"]) for f in frames] == [(0, 5000, 1), (5000, 35000, 2), (35000, 65000, 2)]
    assert frames[1]["frame_ms"] == 5200 and frames[2]["frame_ms"] == 35000


def test_a_long_video_is_thinned_over_its_whole_length_and_says_how_many():
    frames, total = scenes.frames_to_read([(0, 3_600_000)], 10000, 6)
    assert total == 360 and len(frames) == 6
    assert frames[0]["start_ms"] == 0 and frames[-1]["start_ms"] > 3_000_000 and frames[-1]["end_ms"] == 3_600_000
    assert all(a["end_ms"] == b["start_ms"] for a, b in zip(frames, frames[1:]))


# --- OCR lines

def _words(*lines):
    table = {k: [] for k in ("text", "conf", "block_num", "par_num", "line_num", "left", "top", "width", "height")}
    for block, (text, left, top, conf) in enumerate(lines, 1):
        for word in text.split():
            for key, value in (("text", word), ("conf", conf), ("block_num", block), ("par_num", 1), ("line_num", 1),
                               ("left", left), ("top", top), ("width", 10 * len(word)), ("height", 20)):
                table[key].append(value)
            left += 10 * len(word) + 10
    return table


def test_a_receipt_line_joins_its_amount_and_a_date_its_clock():
    lines = ocr_lines.lines_from_words(_words(
        ("TOTAL", 30, 280, 96), ("$29.43", 450, 280, 90), ("06/22/2025", 140, 140, 90), ("06:01 PM", 310, 140, 88), ("~", 5, 5, 95)), 560, 900)
    assert [line["text"] for line in lines] == ["06/22/2025 06:01 PM", "TOTAL $29.43"]
    assert lines[0]["parsed"] == [{"type": "datetime", "value": "2025-06-22T18:01", "printed": "06/22/2025 06:01 PM"}]
    assert lines[1]["parsed"][0]["value"] == "29.43 USD"
    assert lines[1]["box"] == [0.0536, 0.3111, 0.9107, 0.3333]


def test_words_far_apart_that_are_no_value_stay_apart():
    lines = ocr_lines.lines_from_words(_words(("Left column", 10, 100, 95), ("Right column", 700, 100, 95)), 1000, 1000)
    assert [line["text"] for line in lines] == ["Left column", "Right column"]


def test_an_overlay_is_a_line_on_most_frames_at_one_height_near_an_edge():
    def frame(text):
        return [{"text": text, "box": [0.02, 0.95, 0.4, 0.99]}, {"text": "SHOP", "box": [0.3, 0.5, 0.5, 0.6]}]
    frames = [frame("a"), frame("b"), frame("c")]
    ocr_lines.mark_overlays(frames)
    assert all(f[0].get("overlay") and not f[1].get("overlay") for f in frames)
    alone = [frame("a")]
    ocr_lines.mark_overlays(alone)
    assert not alone[0][0].get("overlay")


def _clock_item(frame_ms, value):
    return {"anchor": {"start_ms": frame_ms, "end_ms": frame_ms, "frame_ms": frame_ms}, "text": value,
            "parsed": [{"type": "datetime", "value": value, "printed": value}]}


def test_a_misread_clock_that_does_not_run_with_the_clip_is_marked_and_keeps_its_words():
    lines = [_clock_item(0, "2025-06-15T00:38:05"), _clock_item(5000, "2025-06-15T00:38:18"), _clock_item(10000, "2025-06-15T00:38:15")]
    assert media_facts.check_clocks(lines) == 1
    marked = lines[1]["parsed"][0]
    assert marked["unclear"] and "value" not in marked and "00:38:10" in marked["why"] and lines[1]["text"] == "2025-06-15T00:38:18"
    assert lines[0]["parsed"][0]["value"] and lines[2]["parsed"][0]["value"]


def test_two_clocks_that_disagree_are_both_kept():
    lines = [_clock_item(0, "2025-06-15T00:38:05"), _clock_item(5000, "2025-06-15T00:39:18")]
    assert media_facts.check_clocks(lines) == 0


# --- the image model's answer

def test_boxes_become_fractions_and_a_broken_one_is_left_out():
    answer = json.dumps({"description": " A road at night. ", "people": [{"looks": "red coat", "box": [0, 0, 100, 280]}],
                         "objects": [{"label": "sign", "detail": "", "box": [500, 100, 400, 200]},
                                     {"label": "car", "detail": "blue", "box": [56, 28, 112, 56]},
                                     {"label": "car", "detail": "blue", "box": [56, 28, 112, 56]}]})
    seen = look.read_answer(answer, (1120, 560), "qwen2.5vl:3b")
    assert seen["description"] == "A road at night."
    assert seen["people"][0]["box"] == [0.0, 0.0, 0.0893, 0.5]
    assert seen["objects"] == [{"label": "sign"}, {"label": "car", "text": "blue", "box": [0.05, 0.05, 0.1, 0.1]}]
    assert look.read_answer(answer, (1120, 560), "qwen3-vl:4b")["objects"][1]["box"] == [0.056, 0.028, 0.112, 0.056]


# --- people

def _at(ms):
    return {"start_ms": ms, "end_ms": ms + 1000, "frame_ms": ms}


def test_one_person_on_two_frames_is_one_number_and_another_gets_their_own():
    frames = [(_at(0), [{"text": "red coat and black hat", "box": [0.1, 0.1, 0.3, 0.9]}]),
              (_at(1000), [{"text": "person in a red coat, black hat", "box": [0.12, 0.1, 0.32, 0.9]},
                           {"text": "green shirt, glasses", "box": [0.6, 0.1, 0.8, 0.9]}])]
    found = people.tracks(frames)
    assert [(p["person"], len(p["sightings"])) for p in found] == [("person 1", 2), ("person 2", 1)]
    assert found[0]["anchor"] == {"start_ms": 0, "end_ms": 2000}


def test_two_people_dressed_alike_are_never_joined_by_guess():
    alike = [{"text": "white shirt"}, {"text": "white shirt"}]
    assert len(people.tracks([(_at(0), alike), (_at(1000), alike)])) == 4


# --- events

def test_an_event_takes_its_time_from_the_readings_it_names_and_none_without():
    layers = [{"kind": "speech", "items": [{"id": "speech-1:1", "text": "Stop for gas?", "anchor": {"start_ms": 2000, "end_ms": 4000}}]},
              {"kind": "ocr", "items": [{"id": "ocr-1:1", "text": "EASTLITH", "anchor": {"start_ms": 9000, "end_ms": 12000, "frame_ms": 9000}}]}]
    group = events.stretches(layers)[0]
    assert group[1][2] == "00:09-00:12 printed: EASTLITH"
    made, left_out = events.read_answer(json.dumps({"events": [
        {"text": "They talk about gas and pass a sign.", "readings": [2, 1, 2]}, {"text": "A crash.", "readings": [9]}]}), group)
    assert made == [{"anchor": {"start_ms": 2000, "end_ms": 12000}, "text": "They talk about gas and pass a sign.",
                     "rests_on": ["ocr-1:1", "speech-1:1"]}]
    assert left_out == 1


# --- the whole reading, beside another provider's text

def test_audio_text_is_unchanged_and_each_line_points_to_its_time(monkeypatch):
    monkeypatch.setattr(media_facts, "probe", lambda path: {"format": {"tags": {"creation_time": "2025-06-15T03:14:09Z"}}})
    text = "Where are you? Still at Ray's."
    metadata = {"file_type": "audio", "duration_seconds": 6.0, "transcription_model": "m", "transcription_segments": [
        {"start": 0.4, "end": 1.9, "text": "Where are you?", "speaker": "A"}, {"start": 2.0, "end": 4.5, "text": "Still at Ray's.", "speaker": "B"}]}
    assemble.attach("x.m4a", "x.m4a", metadata, text)
    found = metadata["reading"]
    assert problems(found, text) == []
    held = covering(found, 15, 20)
    assert [(h["item"], h["anchor"]) for h in held] == [("speech-1:2", {"start_ms": 2000, "end_ms": 4500})]
    said = [i for _, i in items(found, "speech")]
    assert [i["speaker"] for i in said] == ["speaker 1", "speaker 2"]
    assert [i["utc"] for _, i in items(found, "metadata")] == ["2025-06-15T03:14:09Z"]


def test_a_video_with_failed_parts_says_so_in_its_layers(monkeypatch):
    monkeypatch.setattr(media_facts, "probe", lambda path: {})
    metadata = {"file_type": "video", "duration_seconds": 70, "transcription_status": "failed", "transcription_error": "no decoder",
                "frame_provider": "tesseract", "frame_count": 3, "frames_failed": 1, "frame_failure_reasons": "ffmpeg failed",
                "frames": [{"time": "00:00", "text": "GATE 4"}, {"time": "01:00", "text": "GATE 5"}]}
    text = "[Video Frame Text (OCR)]\n[00:00] GATE 4\n\n[01:00] GATE 5"
    assemble.attach("v.mp4", "v.mp4", metadata, text)
    layers = {one["kind"]: one for one in metadata["reading"]["layers"]}
    assert layers["speech"]["state"] == "failed" and "no decoder" in layers["speech"]["reason"]
    assert layers["ocr"]["state"] == "partial" and layers["ocr"]["items"][1]["anchor"] == {"start_ms": 60000, "end_ms": 70000, "frame_ms": 60000}
    assert [text[a["start_char"]:a["end_char"]] for a in metadata["reading"]["text_anchors"]] == ["GATE 4", "GATE 5"]


def test_a_fault_in_the_layers_never_costs_the_text(monkeypatch):
    monkeypatch.setattr(assemble, "_attach_audio", lambda *a: 1 / 0)
    metadata = {"file_type": "audio"}
    assemble.attach("x.m4a", "x.m4a", metadata, "words")
    assert "reading" not in metadata


def test_the_switch_leaves_the_text_alone(monkeypatch):
    monkeypatch.setattr(assemble.settings, "reading_layers_enabled", False)
    metadata = {"file_type": "audio", "transcription_segments": [{"start": 0, "end": 1, "text": "a"}]}
    assemble.attach("x.m4a", "x.m4a", metadata, "a")
    assert "reading" not in metadata


def test_a_whole_audio_read_keeps_the_layers_beside_the_document(monkeypatch, tmp_path):
    path = tmp_path / "note.m4a"
    path.write_bytes(b"x")
    monkeypatch.setattr(media_facts, "probe", lambda p: {})

    async def heard(file_path, progress_callback=None):
        return reader.ExtractedDocument(text="Hello.", metadata={"file_type": "audio", "transcription": "Hello.", "transcription_model": "m",
                                        "transcription_segments": [{"start": 0, "end": 1, "text": "Hello."}]})
    monkeypatch.setattr(reader, "_extract_audio", heard)
    doc = asyncio.run(reader.extract_text(str(path), "note.m4a"))
    assert doc.text == "Hello." and doc.metadata["reading"]["layers"][0]["items"][0]["text"] == "Hello."


# --- this machine's models

class _Unreachable(ConnectionError):
    pass


@pytest.fixture
def local(monkeypatch):
    import sys
    import types

    module = types.ModuleType("services.local_models")
    module.LocalModelUnavailable = _Unreachable
    module.enabled = lambda: True
    module.speech_label = lambda: "whisper.cpp/small"
    module.config = lambda: {"speech": {"sha256": "ab"}}
    module.run_record = lambda name: {"model_digest": "cd", "temperature": 0, "seed": 7}
    monkeypatch.setitem(sys.modules, "services.local_models", module)
    import services
    monkeypatch.setattr(services, "local_models", module, raising=False)
    monkeypatch.setattr(assemble.settings, "openai_transcription_model", "whisper.cpp/small")
    return module


def _video(monkeypatch, tmp_path, *, see, hear_text="We stop for gas."):
    from PIL import Image

    def take(path, ms, out):
        Image.new("RGB", (96, 54), (ms // 100 % 255, 0, 0)).save(out)
    monkeypatch.setattr(scenes, "take_frame", take)
    monkeypatch.setattr(scenes, "cuts", lambda path, timeout: [8000])
    monkeypatch.setattr(media_facts, "probe", lambda path: {"format": {"tags": {"creation_time": "2025-06-15T04:38:05Z"}}})
    monkeypatch.setattr(reader, "_extract_audio_track", lambda path, out: "a.wav")
    stamps = iter(["06/15/2025 12:38:05 AM", "06/15/2025 12:38:13 AM"])
    monkeypatch.setattr(ocr_lines, "read_lines", lambda picture: ocr_lines.lines_from_words(
        _words((next(stamps), 10, 950, 92)), 1000, 1000))
    monkeypatch.setattr(look, "look", see)

    async def hear(path):
        return reader.ExtractedDocument(text=hear_text, metadata={"transcription_model": "whisper.cpp/small", "transcription_segments": [
            {"start": 1, "end": 3, "text": hear_text, "speaker": "not_identified"}]})

    async def happens(layers):
        return [{"anchor": {"start_ms": 0, "end_ms": 8000}, "text": "A road sign is passed.", "rests_on": [layers[1]["items"][0]["id"]]}], 0
    monkeypatch.setattr(events, "events", happens)
    metadata = {"file_type": "video", "duration_seconds": 20.0, "width": 96, "height": 54, "has_audio": True}
    text = asyncio.run(assemble.video("v.mp4", "v.mp4", metadata, hear))
    return text, metadata


def test_a_video_read_here_has_every_layer_and_each_passage_has_its_second(monkeypatch, tmp_path, local):
    async def see(picture):
        return {"description": "A dark road.", "people": [], "objects": [{"label": "road sign", "box": [0.1, 0.1, 0.2, 0.2]}]}
    text, metadata = _video(monkeypatch, tmp_path, see=see)
    found = metadata["reading"]
    assert problems(found, text) == []
    assert {one["kind"]: one["state"] for one in found["layers"]} == dict.fromkeys(
        ("scenes", "speech", "ocr", "description", "objects", "people", "metadata", "events"), "read")
    clocks = [i for _, i in items(found, "ocr")]
    assert [(i["overlay"], i["parsed"][0]["value"], i["anchor"]["start_ms"]) for i in clocks] == [
        (True, "2025-06-15T00:38:05", 0), (True, "2025-06-15T00:38:13", 8000)]
    place = text.index("12:38:13")
    assert covering(found, place, place + 8)[0]["anchor"]["frame_ms"] == 8200
    assert "[00:01] We stop for gas." in text and "Speakers are not told apart." in found["layers"][1]["notes"]
    assert {i["source"] for _, i in items(found, "metadata")} == {"container", "overlay"}
    assert found["layers"][3]["producer"]["digest"] == "cd"


def test_a_frame_the_model_could_not_describe_is_said_and_the_rest_is_kept(monkeypatch, tmp_path, local):
    calls = []

    async def see(picture):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("no usable answer")
        return {"description": "A dark road.", "people": [], "objects": []}
    text, metadata = _video(monkeypatch, tmp_path, see=see)
    described = next(one for one in metadata["reading"]["layers"] if one["kind"] == "description")
    assert described["state"] == "partial" and len(described["items"]) == 1
    assert text.startswith("[Not Read]\n1 of 2 frames could not be described: no usable answer")
    assert metadata["extraction_incomplete"]


def test_a_model_server_that_is_down_stops_the_file_instead_of_leaving_holes(monkeypatch, tmp_path, local):
    async def see(picture):
        raise _Unreachable("down")
    with pytest.raises(_Unreachable):
        _video(monkeypatch, tmp_path, see=see)
