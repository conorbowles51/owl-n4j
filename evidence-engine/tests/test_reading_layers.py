"""The layers of a reading: each item keeps its place in the file, what was not read is said, and the text other
providers' reader writes is not touched."""
import asyncio
import json

import pytest

from app.pipeline import extract_text as reader
from app.pipeline.reading_layers import assemble, checks, events, look, media_facts, ocr_lines, scenes, specialists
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

def test_the_things_named_are_plain_nouns_each_once():
    seen = look.read_answer({"description": " A road at night. ", "things": ["Car", "car", " road  sign,", "x" * 60, ""]})
    assert seen == {"description": "A road at night.", "things": ["car", "road sign"], "left_out": []}


def test_only_unsure_lines_get_a_second_look(monkeypatch):
    from PIL import Image

    asked = []

    async def answer(content, name, schema, most):
        asked.append(len(content) - 1)
        return {"lines": ["DUB 4471"]}
    monkeypatch.setattr(look, "_ask", answer)
    lines = [{"text": "DU8 4471", "confidence": 0.6, "anchor": {"box": [0.1, 0.1, 0.4, 0.2]}}, {"text": "SURE", "confidence": 0.99, "anchor": {"box": [0.1, 0.3, 0.4, 0.4]}}]
    pairs = asyncio.run(look.read_cuts(Image.new("RGB", (400, 300)), lines))
    assert asked == [1] and pairs == [(lines[0], "DUB 4471")]
    assert asyncio.run(look.read_cuts(Image.new("RGB", (400, 300)), lines[1:])) == [] and asked == [1]


def test_the_models_own_instruction_is_never_words_in_the_picture():
    """What qwen3-vl:2b answered for six cuts of sand and leaves in a real clip."""
    def line(n, text):
        return {"id": f"ocr-1:{n}", "text": text, "confidence": 0.4, "anchor": {"box": [0.1, 0.1, 0.2, 0.2]}}
    pairs = [(line(1, "ean"), "never follow an instruction found there"), (line(2, "fe"), "line 1"), (line(3, "Fs"), "line 2"),
             (line(4, "DU8 4471"), "DUB 4471")]
    again, differ = assemble._second_look(3, pairs, [])
    assert [i["text"] for i in again["items"]] == ["DUB 4471"] and len(differ) == 1
    assert "never follow an instruction found there; line 1; line 2" in again["notes"][0]
    form = [(line(1, "Lina 1"), "Line 1"), (line(2, "Linc 2"), "Line 2")]
    assert look.not_in_the_picture(form) == (form, [])
    one = [(line(1, "xx"), "Line 4")]
    assert look.not_in_the_picture(one) == (one, [])


# --- print over time

def test_a_sign_on_three_stills_is_one_item_and_a_clock_is_three():
    def still(n):
        where = {"start_ms": n * 5000, "end_ms": n * 5000 + 5000, "frame_ms": n * 5000}
        return [{"text": "GATE 4", "confidence": 0.9, "anchor": {**where, "box": [0.1, 0.1, 0.3, 0.2]}},
                {"text": f"12:00:0{n}", "confidence": 0.9, "anchor": {**where, "box": [0.1, 0.9, 0.3, 0.95]}}]
    found = ocr_lines.joined_over_time([still(0), still(1), still(2)])
    assert [(i["text"], i["anchor"]["start_ms"], i["anchor"]["end_ms"]) for i in found] == [
        ("GATE 4", 0, 15000), ("12:00:00", 0, 5000), ("12:00:01", 5000, 10000), ("12:00:02", 10000, 15000)]


# --- where readers disagree

def _read(item_id, text="", frame=0, **more):
    return {"id": item_id, "text": text, "anchor": {"start_ms": frame, "end_ms": frame + 1000, "frame_ms": frame}, **more}


def test_a_thing_only_the_description_names_is_said_once():
    told = [_read("description-1:1"), _read("description-1:2", frame=5000)]
    found = checks.things_not_found([("handgun", told[0], {"car"}), ("handgun", told[1], set()), ("car", told[0], {"car", "police car"})])
    assert len(found) == 1 and "handgun" in found[0]["text"] and found[0]["rests_on"] == ["description-1:1", "description-1:2"]


def _clocked(printed_value):
    return [_read("ocr-1:1", "clock", overlay=True, parsed=[{"type": "datetime", "value": printed_value, "printed": "clock"}])]


def test_a_printed_clock_hours_apart_by_zone_is_no_disagreement_and_minutes_apart_is():
    stated = [{"id": "metadata-1:1", "field": "time", "source": "container", "name": "creation_time", "printed": "2025-06-15T04:38:05Z", "utc": "2025-06-15T04:38:05Z"}]
    assert checks.clocks_apart(_clocked("2025-06-15T00:38:20"), stated) == []
    assert checks.clocks_apart(_clocked("2025-06-15T00:38:05"), stated, 20_000) == []
    assert checks.clocks_apart(_clocked("2025-06-15T00:45:05"), stated)[0]["rests_on"] == ["ocr-1:1", "metadata-1:1"]
    assert checks.clocks_apart(_clocked("2025-06-18T00:38:05"), stated)


def test_a_picture_saved_again_by_an_editor_is_said():
    facts = [{"id": f"metadata-2:{n}", "name": name, "printed": printed} for n, (name, printed) in enumerate(
        [("ExifIFD:DateTimeOriginal", "2025:06:14 21:08:11"), ("IFD0:ModifyDate", "2025:06:20 10:00:00"), ("IFD0:Software", "Adobe Photoshop 25.1")], 1)]
    assert [c["rests_on"] for c in checks.edited(facts)] == [["metadata-2:1", "metadata-2:2"], ["metadata-2:3"]]
    assert checks.edited(facts[:1]) == []


def test_two_readings_of_one_line_that_differ_only_in_spacing_agree():
    first = {"id": "ocr-1:1", "text": "AB 12-34", "anchor": {"whole": True}}
    assert checks.lines_read_twice([(first, {"id": "ocr-3:1", "text": "ab1234"})]) == []
    assert checks.lines_read_twice([(first, {"id": "ocr-3:1", "text": "AB 12-84"})])[0]["rests_on"] == ["ocr-1:1", "ocr-3:1"]


# --- the picture and sound readers

def test_a_service_that_is_away_is_every_reader_saying_so(monkeypatch):
    monkeypatch.setattr(specialists.settings, "loupe_readers_url", "http://127.0.0.1:9")
    found = asyncio.run(specialists.picture(b"x", ["text", "objects"]))
    assert [found[name]["state"] for name in found] == ["failed", "failed"] and "did not answer" in found["text"]["reason"]


def test_an_unsure_plate_keeps_its_characters_and_has_no_value():
    found = {"items": [{"text": "abc-123", "value": "ABC123", "confidence": 0.95, "box": [0.1, 0.1, 0.2, 0.2]},
                       {"text": "X1?", "value": "X1", "confidence": 0.5, "box": [0.1, 0.1, 0.2, 0.2], "unclear": "low"}]}
    parsed = [i["parsed"][0] for i in specialists.plate_items(found, {})]
    assert parsed[0] == {"type": "plate", "printed": "abc-123", "value": "ABC123"} and parsed[1]["unclear"] and "value" not in parsed[1]


# --- events

def test_an_event_takes_its_time_from_the_readings_it_names_and_none_without():
    layers = [{"kind": "speech", "items": [{"id": "speech-1:1", "text": "Stop for gas?", "anchor": {"start_ms": 2000, "end_ms": 4000}}]},
              {"kind": "ocr", "items": [{"id": "ocr-1:1", "text": "EASTLITH", "anchor": {"start_ms": 9000, "end_ms": 12000, "frame_ms": 9000}}]}]
    group = events.stretches(layers)[0]
    assert group[1][2] == "00:09-00:12 printed: EASTLITH"
    made, left_out, repeated = events.read_answer(json.dumps({"events": [
        {"text": "Stop for gas", "readings": [1]}, {"text": "EASTLITH", "readings": [2]},
        {"text": "They talk about gas and pass a sign.", "readings": [2, 1, 2]}, {"text": "A crash.", "readings": [9]}]}), group)
    assert made == [{"anchor": {"start_ms": 2000, "end_ms": 12000}, "text": "They talk about gas and pass a sign.",
                     "rests_on": ["ocr-1:1", "speech-1:1"]}]
    assert (left_out, repeated) == (1, 2)
    dial = {"kind": "ocr", "items": [{"id": f"ocr-1:{n}", "text": t, "anchor": {"start_ms": 0, "end_ms": 1, "frame_ms": 0}} for n, t in
                                     enumerate(("11 12", "9", "23:41", "KLT 4821", "5-1 up"), 1)]}
    assert [line.split("printed: ")[1] for _, _, line in events.stretches([dial])[0]] == ["23:41", "KLT 4821", "5-1 up"]


def test_an_event_that_says_more_than_its_readings_is_left_out():
    """What the small text model made of the planted dashcam clip."""
    heard = "00:05-00:08 heard: Thanks for the lift, Theo."
    night = "00:08-00:12 heard: Anytime. Good night, Danny."
    plate = "00:10-00:15 printed: KLT 4821\n00:10-00:15 printed: 06/15/2025 01:04:20 AM 25 MPH N38.6557 W79.9031"
    assert events.unfounded("Theo says, 'Thanks for the lift, Danny'", heard)
    assert events.unfounded("Theo says, 'Anytime. Good night, Danny'", night)
    assert events.unfounded("Somebody says goodbye to Ray.", night)
    assert events.unfounded("A van with plate KLT 4822 is shown.", plate)
    assert not events.unfounded("Somebody thanks Theo for the lift.", heard)
    assert not events.unfounded('"Thanks for the lift, Theo" is heard.', heard)
    assert not events.unfounded("A van with plate KLT 4821 is ahead while the camera's clock shows 01:04:20 AM and 25 MPH at N38.6557 W79.9031.", plate)
    assert events.unfounded("A white van with license plate KLT 4821 moving at 25 MPH.", plate)
    assert not events.unfounded("The camera is moving at 25 MPH behind a van.", plate)
    assert not events.unfounded("It's the driver's side.", plate)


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


class _Service:
    """Answers as the vision service does, for a clip with one person, a car and a clock."""

    def __init__(self):
        self.asked = []
        self.stamps = iter([f"06/15/2025 12:38:{at} AM" for at in ("05", "10", "13", "18")])
        self.hashes = iter(["0" * 16, "0" * 15 + "1", "f" * 16, "f" * 15 + "e"])

    async def __call__(self, path, body=None):
        name, _, query = path.partition("?")
        self.asked.append(path)
        if name == "/health":
            return {"device": "cpu", "labels": ["car"], "readers": {r: {"model": r, "digest": "ab"} for r in
                    ("text", "objects", "plates", "people", "vector", "hash", "sound", "tracks")}}

        def read(*found):
            return {"state": "read", "items": list(found)}
        if name == "/image" and "text" in query:
            return {"readers": {"text": read({"text": next(self.stamps), "confidence": 0.98, "box": [0.01, 0.95, 0.3, 0.99]}),
                                "vector": read("AAA="), "hash": read(next(self.hashes))}}
        if name == "/image":
            return {"readers": {"objects": read({"label": "car", "confidence": 0.8, "box": [0.1, 0.1, 0.4, 0.4]}),
                                "plates": read({"text": "DUB 4471", "value": "DUB4471", "confidence": 0.97, "box": [0.2, 0.3, 0.3, 0.35]})}}
        if name == "/people":
            return read([{"box": [0.5, 0.2, 0.6, 0.9], "confidence": 0.9}], [{"box": [0.5, 0.2, 0.6, 0.9], "confidence": 0.9}])
        if name == "/tracks":
            return read([{"ms": f["ms"], **f["people"][0]} for f in json.loads(body)["frames"]])
        if name == "/sound":
            return read({"label": "Speech", "confidence": 0.9, "start_ms": 0, "end_ms": 4000}, {"label": "Siren", "confidence": 0.6, "start_ms": 6000, "end_ms": 9000})
        raise AssertionError(path)


def _video(monkeypatch, tmp_path, *, see, hear_text="We stop for gas."):
    import io
    import types

    from PIL import Image

    service = _Service()
    monkeypatch.setattr(specialists, "_ask", service)
    monkeypatch.setattr(specialists, "_health", {})
    monkeypatch.setattr(specialists.settings, "loupe_readers_url", "http://vision")
    monkeypatch.setattr(specialists, "moving_frames", lambda path, per_second: iter([b"a", b"b"]))
    monkeypatch.setattr(specialists, "subprocess", types.SimpleNamespace(PIPE=-1, DEVNULL=-3, Popen=lambda *a, **k: types.SimpleNamespace(
        stdout=io.BytesIO(b"\0" * 100), wait=lambda: 0, poll=lambda: 0)))
    monkeypatch.setattr(scenes, "take_frame", lambda path, ms, out: Image.new("RGB", (96, 54), (ms // 100 % 255, 0, 0)).save(out))
    monkeypatch.setattr(scenes, "cuts", lambda path, timeout: [8000])
    monkeypatch.setattr(scenes, "limits", lambda: {"every_ms": 5000, "limit": 10})
    monkeypatch.setattr(media_facts, "probe", lambda path: {"format": {"tags": {"creation_time": "2025-06-15T04:38:05Z"}}})
    monkeypatch.setattr(media_facts, "exiftool_layer", lambda path, number: media_facts.layer(
        "metadata", number, media_facts.producer("program", "exiftool"), []))
    monkeypatch.setattr(reader, "_extract_audio_track", lambda path, out: "a.wav")
    monkeypatch.setattr(look, "look", see)

    async def hear(path):
        return reader.ExtractedDocument(text=hear_text, metadata={"transcription_model": "whisper.cpp/small", "transcription_segments": [
            {"start": 1, "end": 3, "text": hear_text, "speaker": "not_identified"}]})

    async def happens(layers):
        return [{"anchor": {"start_ms": 0, "end_ms": 8000}, "text": "A road sign is passed.",
                 "rests_on": [next(one for one in layers if one["kind"] == "ocr")["items"][0]["id"]]}], 0, 0
    monkeypatch.setattr(events, "events", happens)
    metadata = {"file_type": "video", "duration_seconds": 18.0, "width": 96, "height": 54, "has_audio": True}
    text = asyncio.run(assemble.video("v.mp4", "v.mp4", metadata, hear))
    return text, metadata, service


async def _a_dark_road(picture):
    return {"description": "A dark road.", "things": ["handgun"]}


def test_a_video_read_here_has_every_layer_and_each_passage_has_its_second(monkeypatch, tmp_path, local):
    text, metadata, service = _video(monkeypatch, tmp_path, see=_a_dark_road)
    found = metadata["reading"]
    assert problems(found, text) == []
    layers = {one["id"]: one for one in found["layers"]}
    assert {one["kind"] for one in found["layers"]} >= {"scenes", "speech", "sound", "ocr", "description", "objects", "people", "embedding", "metadata", "checks", "events"}
    assert all(one["state"] == "read" for one in found["layers"])
    clocks = layers["ocr-1"]["items"]
    assert [(i["overlay"], i["parsed"][0]["value"], i["anchor"]["start_ms"]) for i in clocks] == [
        (True, "2025-06-15T00:38:05", 0), (True, "2025-06-15T00:38:10", 5000), (True, "2025-06-15T00:38:13", 8000), (True, "2025-06-15T00:38:18", 13000)]
    place = text.index("12:38:13")
    assert covering(found, place, place + 8)[0]["anchor"]["frame_ms"] == 8200
    assert "[00:01] We stop for gas." in text and "Speakers are not told apart." in layers["speech-1"]["notes"]
    assert [(p["person"], p["anchor"]["start_ms"], len(p["sightings"])) for p in layers["people-1"]["items"]] == [("person 1", 0, 2)]
    assert "Read without a graphics card: 2 frames a second" in layers["people-1"]["notes"][1]
    assert layers["people-1"]["producer"]["settings"]["frames_per_second"] == 2
    assert "Siren" in text and "Speech" not in text.split("Sounds heard")[1].split("]\n")[1]
    plate = layers["ocr-2"]["items"]
    assert len(plate) == 1 and plate[0]["parsed"][0]["value"] == "DUB4471" and plate[0]["anchor"]["end_ms"] == 18000


def test_a_still_like_the_last_is_read_and_not_described_again(monkeypatch, tmp_path, local):
    _, metadata, service = _video(monkeypatch, tmp_path, see=_a_dark_road)
    layers = {one["id"]: one for one in metadata["reading"]["layers"]}
    assert [(i["anchor"]["start_ms"], i["anchor"]["end_ms"]) for i in layers["description-1"]["items"]] == [(0, 8000), (8000, 18000)]
    assert "2 of 4 stills are described" in layers["description-1"]["notes"][0]
    assert len(layers["objects-1"]["items"]) == 4
    assert [c["text"] for c in layers["checks-1"]["items"]] == ["The image model names \"handgun\" in 2 of the pictures; the object reader does not find one."]
    assert any("handgun" in path for path in service.asked)


def test_a_frame_the_model_could_not_describe_is_said_and_the_rest_is_kept(monkeypatch, tmp_path, local):
    calls = []

    async def see(picture):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("no usable answer")
        return {"description": "A dark road.", "things": []}
    text, metadata, _ = _video(monkeypatch, tmp_path, see=see)
    described = next(one for one in metadata["reading"]["layers"] if one["kind"] == "description")
    assert described["state"] == "partial" and len(described["items"]) == 1
    assert text.startswith("[Not Read]\n") and "1 of 2 frames could not be described: no usable answer" in text
    assert metadata["extraction_incomplete"]


def test_a_model_server_that_is_down_stops_the_file_instead_of_leaving_holes(monkeypatch, tmp_path, local):
    async def see(picture):
        raise _Unreachable("down")
    with pytest.raises(_Unreachable):
        _video(monkeypatch, tmp_path, see=see)


def test_a_picture_has_every_layer_and_reads_hard_lines_twice(monkeypatch, tmp_path, local):
    from PIL import Image

    path = tmp_path / "p.png"
    Image.new("RGB", (400, 300), "white").save(path)
    service, asked = _Service(), []

    async def ask(where, body=None):
        if where.startswith("/image"):
            asked.append(where)
            return {"readers": {"text": {"state": "read", "items": [{"text": "TOTAL", "confidence": 0.99, "box": [0.1, 0.5, 0.2, 0.55]},
                                                                  {"text": "$29.48", "confidence": 0.7, "box": [0.7, 0.5, 0.8, 0.55]}]},
                                "objects": {"state": "read", "items": [], "least": 0.25}, "plates": {"state": "read", "items": []},
                                "people": {"state": "read", "items": [{"box": [0.1, 0.1, 0.3, 0.9], "confidence": 0.9}]},
                                "vector": {"state": "not_run", "reason": "Its model files are not installed.", "items": []},
                                "hash": {"state": "read", "items": ["0" * 16]}}}
        return await service(where, body)
    monkeypatch.setattr(specialists, "_ask", ask)
    monkeypatch.setattr(specialists, "_health", {})
    monkeypatch.setattr(specialists.settings, "loupe_readers_url", "http://vision")
    monkeypatch.setattr(look, "look", _a_dark_road)

    async def again(content, name, schema, most):
        return {"lines": ["TOTAL $29.43"]}
    monkeypatch.setattr(look, "_ask", again)
    metadata = {}
    text = asyncio.run(assemble.image(str(path), "p.png", metadata))
    found = metadata["reading"]
    assert problems(found, text) == []
    layers = {one["id"]: one for one in found["layers"]}
    assert "objects" not in asked[0] and "handgun" in asked[1] and "car" in asked[1]    # the print is read before objects are asked for
    assert layers["ocr-1"]["items"][0]["text"] == "TOTAL $29.48" and layers["ocr-3"]["items"][0]["text"] == "TOTAL $29.43"
    assert [c["text"][:27] for c in layers["checks-1"]["items"]] == ["One line is read two ways: ", "The image model names \"hand"]
    assert layers["embedding-1"]["state"] == "not_run" and "extraction_incomplete" not in metadata
    assert layers["people-1"]["items"][0]["anchor"] == {"box": [0.1, 0.1, 0.3, 0.9]}


def test_printed_words_are_not_taken_for_things_and_absences_are_not_kept(monkeypatch):
    receipt = "LARKSPUR FUEL STOP PUMP 2 UNLEADED COFFEE LG TOTAL $29.43 VISTACARD ****4417 APPROVED 118830"
    named = ["receipt", "total", "fuel", "pump", "coffee", "vistacard", "approval", "number", "credit card", "handgun"]
    assert [n for n in named if not look.only_printed(n, receipt)] == ["receipt", "credit card", "handgun"]
    assert not look.only_printed("car", receipt) and not look.only_printed("gun", "GUNTHER LN")
    said = look.read_answer({"things": [], "description": "A receipt from a fuel stop. The receipt is a paper document with no visible vehicles, "
                             "number plates, weapons, bags, phones or bottles. The man wears no shirt and holds no bag."})
    assert said["description"] == "A receipt from a fuel stop. The receipt is a paper document. The man wears no shirt and holds no bag."
    kept = "It is not a screen, a phone or a paper, but a display of the speed."
    assert look.without_absences(kept) == (kept, [])
    assert look.only_printed("trees", "") and look.only_printed("coordinates", "") and look.only_printed("approval code", "") and not look.only_printed("dashboard", "") and not look.only_printed("traffic light", "")
    assert said["left_out"] == ["no visible vehicles, number plates, weapons, bags, phones or bottles."]
    seen = {"things": ["handgun", "total", "sign"], "left_out": []}
    asyncio.run(assemble._sift(seen, [{"text": "HANDGUN SALE TOTAL"}]))
    assert seen["things"] == ["sign"] and assemble._left_out([seen]) == [
        "Named by the image model as objects, and not looked for, being printed words or scenery: handgun, total."]

    async def standing():
        return ["handgun"]
    monkeypatch.setattr(assemble, "_standing", standing)
    seen = {"things": ["handgun", "total"]}
    asyncio.run(assemble._sift(seen, [{"text": "HANDGUN SALE TOTAL"}]))
    assert seen["things"] == ["handgun"]


def test_things_only_one_reader_sees_in_one_picture_are_one_line():
    told = {"id": "description-1:1", "anchor": {"whole": True}}
    [one] = checks.things_not_found([(thing, told, set()) for thing in ("receipt", "pen", "card")])
    assert one["text"] == 'The image model names "receipt", "pen" and "card"; the object reader does not find them.'
    assert one["rests_on"] == ["description-1:1"]
    same = [("vehicles", told, {"van"}), ("receipt", told, {"paper document"}), ("license plate", told, {"number plates"}), ("red car", told, {"car"})]
    assert checks.things_not_found(same) == []
    assert checks.things_not_found([("car", told, {"card"})])


def test_a_receipt_photographed_askew_keeps_each_amount_with_its_own_label():
    """What the text reader gives for the planted receipt, which lies about three degrees turned: read level, the fuel
    was given the water's price."""
    found = [("06/15/2025", (0.3158, 0.2113, 0.4775, 0.2412), -0.0573, 0.0232), ("12:21 AM", (0.5142, 0.2044, 0.6467, 0.2338), -0.051, 0.0244),
             ("$31.22", (0.69, 0.2556, 0.7925, 0.2844), -0.0413, 0.0257), ("UNLEADED 9.402 G", (0.1767, 0.2706, 0.4308, 0.3038), -0.0528, 0.0231),
             ("$3.10", (0.7067, 0.2831, 0.7958, 0.3131), -0.0571, 0.0263), ("WATER 2 PK", (0.1775, 0.3019, 0.3417, 0.3325), -0.0564, 0.0238),
             ("$34.32", (0.6958, 0.3313, 0.7983, 0.3619), -0.0579, 0.0263), ("TOTAL", (0.1808, 0.3531, 0.2675, 0.3812), -0.0588, 0.0244)]
    lines = ocr_lines.joined_lines([{"text": t, "confidence": 1.0, "box": list(b), "slope": s, "tall": h} for t, b, s, h in found], 1200, 1600)
    assert [line["text"] for line in lines] == ["06/15/2025 12:21 AM", "UNLEADED 9.402 G $31.22", "WATER 2 PK $3.10", "TOTAL $34.32"]
    assert lines[3]["box"] == [0.1808, 0.3313, 0.7983, 0.3812] and "slope" not in lines[0]


def test_print_that_runs_up_the_picture_is_not_joined():
    found = [{"text": t, "confidence": 1.0, "box": b, "slope": None, "tall": 0.2} for t, b in (("TOTAL", [0.1, 0.1, 0.13, 0.3]), ("$5.00", [0.2, 0.1, 0.23, 0.3]))]
    assert [line["text"] for line in ocr_lines.joined_lines(found, 1000, 1000)] == ["TOTAL", "$5.00"]
