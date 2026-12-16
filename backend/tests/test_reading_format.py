"""The reading format (triage/READING-FORMAT.md): what makes a reading usable, and the values printed in a line."""
import json
import re
from pathlib import Path

import pytest

from services.readings.parsed_values import parse
from services.readings.reading_format import (
    ReadingError, TextBuilder, anchor, clean_box, covering, extent, find_anchors, item_key, layer, problems, producer, reading, require)

ROOT = Path(__file__).resolve().parents[2]
BY = producer("program", "tesseract", version="5")


def _reading(**changes):
    ocr = layer("ocr", 1, BY, [{"text": "GATE 4", "anchor": anchor(start_ms=0, end_ms=5000, frame_ms=0, box=(0.1, 0.1, 0.2, 0.2))}])
    happens = layer("events", 1, producer("model", "m"), [{"text": "A gate.", "anchor": anchor(start_ms=0, end_ms=5000), "rests_on": ["ocr-1:1"]}])
    return {**reading({"kind": "video"}, [ocr, happens], [{"start_char": 0, "end_char": 6, "item": "ocr-1:1"}]), **changes}


def test_the_example_in_the_written_format_is_a_usable_reading():
    written = (ROOT / "triage" / "READING-FORMAT.md").read_text(encoding="utf-8")
    example = json.loads(re.findall(r"```json\n(.*?)```", written, re.S)[-1])
    assert problems(example) == []


def test_a_sound_reading_has_no_faults():
    assert problems(_reading(), "GATE 4") == []
    assert require(_reading())


@pytest.mark.parametrize("spoil, said", [
    (lambda r: r.update(version=2), "version 2"),
    (lambda r: r["layers"][1]["items"][0].update(rests_on=["ocr-1:9"]), "not in this reading"),
    (lambda r: r["layers"][1]["items"][0].update(rests_on=[]), "rests on"),
    (lambda r: r["layers"][0]["items"][0]["anchor"].update(end_ms=-1), "does not run forward"),
    (lambda r: r["layers"][0]["items"][0]["anchor"].pop("frame_ms"), "box with no frame"),
    (lambda r: r["layers"][0]["items"][0]["anchor"].update(box=[0.2, 0.1, 0.1, 0.2]), "outside the picture"),
    (lambda r: r["layers"][0]["items"][0].update(anchor={}), "no place"),
    (lambda r: r["layers"][0].update(state="partial"), "why it was not read"),
    (lambda r: r["layers"][0]["items"][0].update(parsed=[{"type": "plate", "value": "X", "printed": "XYZ"}]), "not in its words"),
    (lambda r: r["text_anchors"][0].update(end_char=99), "outside the text"),
    (lambda r: r["layers"].append(layer("people", 1, BY, [{"person": "Ray", "text": "hat", "anchor": {"whole": True}}])), "only numbered"),
])
def test_each_fault_is_said_in_words(spoil, said):
    found = _reading()
    spoil(found)
    assert any(said in fault for fault in problems(found, "GATE 4"))
    with pytest.raises(ReadingError):
        require(found, "GATE 4")


def test_boxes_outside_the_picture_are_left_out_and_a_rounding_step_is_not():
    assert clean_box((-0.01, 0, 0.5, 1.01)) == [0.0, 0.0, 0.5, 1.0]
    assert clean_box((0, 0, 1.5, 1)) is None and clean_box((0.5, 0, 0.5, 1)) is None and clean_box(None) is None
    assert anchor(page=3, box=(2, 2, 3, 3)) == {"page": 3}


def test_text_and_items_are_joined_both_ways():
    text = TextBuilder().add("[heading]\n").add("GATE 4", "ocr-1:1")
    found = _reading(text_anchors=text.anchors)
    assert covering(found, 12, 13)[0]["item"] == "ocr-1:1" and covering(found, 0, 10) == []
    assert find_anchors("a b a", [("1", "a"), ("2", "a"), ("3", "zz")]) == [
        {"start_char": 0, "end_char": 1, "item": "1"}, {"start_char": 4, "end_char": 5, "item": "2"}]
    assert extent([{"start_ms": 5, "end_ms": 9}, {"start_ms": 1, "end_ms": 6}]) == {"start_ms": 1, "end_ms": 9}


def test_an_item_keeps_its_key_when_the_file_is_read_again_the_same():
    item = _reading()["layers"][0]["items"][0]
    assert item_key("ocr", item) == item_key("ocr", {**item, "id": "ocr-2:7", "confidence": 0.4})
    assert item_key("ocr", item) != item_key("ocr", {**item, "text": "GATE 5"})


@pytest.mark.parametrize("line, expected", [
    ("06/15/2025 12:38:10 AM 53 MPH N38.8004 W79.7018", [("datetime", "2025-06-15T00:38:10"), ("speed", "53 mph"), ("place", "38.8004,-79.7018")]),
    ("06/07/2025 12:30:12 AM", [("date", None), ("time", "00:30:12")]),
    ("TOTAL $1,229.43", [("amount", "1229.43 USD")]),
    ("KLT 4821", [("plate", "KLT4821")]), ("161-D-12345", [("plate", "161-D-12345")]), ("AB12 CDE", [("plate", "AB12CDE")]),
    ("(304) 555-0142", [("phone", "3045550142")]), ("+353 87 123 4567", [("phone", "+353871234567")]),
    ("06:61 PM", []), ("06/22/2825", []), ("IMG 4871", []), ("JUN 2025", []), ("APPROVED 118830", []), ("Ref 0012345678901", []),
])
def test_only_what_is_printed_becomes_a_value(line, expected):
    found = parse(line)
    assert [(v["type"], v.get("value")) for v in found] == expected
    assert all(v["printed"] in line for v in found)


def test_a_date_that_reads_two_ways_gives_both_and_no_value():
    assert parse("04/05/2025")[0]["could_be"] == ["2025-05-04", "2025-04-05"] or parse("04/05/2025")[0]["could_be"] == ["2025-04-05", "2025-05-04"]
