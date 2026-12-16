"""A quoted passage, a claim and an entity point to the second or the box they were read from."""
from app.pipeline.chunk_embed import chunk_document, split_text
from app.pipeline.consolidate_entities import consolidate_entities
from app.pipeline.extract_entities import RawEntity, _dedup_within_file
from app.pipeline.extract_text import ExtractedDocument
from app.pipeline.reading_layers import places
from app.pipeline.resolve_entities import _apply_merges
from services.readings.reading_format import TextBuilder, anchor, layer, producer, reading


def clip(extra=0):
    made = producer("program", "reader")

    def at(start, box=None):
        return anchor(start_ms=start, end_ms=start + 5000, frame_ms=start, box=box)
    clock = [{"text": f"06/15/2025 12:38:{5 + n * 5:02d} AM", "overlay": True, "confidence": 0.98, "anchor": at(n * 5000, [0.1, 0.9, 0.4, 0.95]),
              "parsed": [{"type": "datetime", "value": f"2025-06-15T00:38:{5 + n * 5:02d}", "printed": f"06/15/2025 12:38:{5 + n * 5:02d} AM"}]} for n in range(3)]
    other = [{"text": "DUB 4471", "confidence": 0.97, "anchor": at(5000, [0.2, 0.2, 0.3, 0.3]), "parsed": [{"type": "plate", "value": "DUB4471", "printed": "DUB 4471"}]},
             {"text": "X1 2Y", "confidence": 0.5, "anchor": at(5000, [0.2, 0.2, 0.3, 0.3]), "parsed": [{"type": "plate", "unclear": True, "printed": "X1 2Y"}]},
             {"text": "Call +13045550142", "confidence": 0.95, "anchor": at(10000, [0.5, 0.5, 0.7, 0.6]), "parsed": [{"type": "phone", "value": "+13045550142", "printed": "+13045550142"}]}]
    printed = layer("ocr", 1, made, clock + other)
    persons = layer("people", 1, made, [{"person": f"person {n}", "anchor": anchor(start_ms=0, end_ms=1000 * n), "sightings": []} for n in (1, 2)])
    text = TextBuilder()
    for item in printed["items"]:
        text.add(f"[{item['anchor']['start_ms']}] ").add(item["text"], item["id"]).add("\n")
    for person in persons["items"]:
        text.add(f"Unidentified {person['person']} is in the picture", person["id"]).add("\n")
    text.add("filler line\n" * extra)
    return ExtractedDocument(text=text.text, metadata={"file_type": "video", "reading": reading(
        {"kind": "video", "true_type": "video/mp4", "name": "clip.mp4"}, [printed, persons], text.anchors)})


def raw(name, quote, chunk, category="Person"):
    start = chunk.text.index(quote) + chunk.start_char
    return RawEntity(temp_id=name, category=category, specific_type=category, name=name, source_quote=quote, source_chunk_index=chunk.index,
                     source_location={"quote_start_char": start, "quote_end_char": start + len(quote), "coordinate_space": "document_text"})


def test_a_chunk_knows_its_stretch_and_a_video_is_cut_finer():
    chunks = chunk_document(clip(extra=400), "clip.mp4", "job")
    assert len(chunks) >= 3 and max(len(c.text) for c in chunks) <= 2000
    assert (chunks[0].metadata["start_ms"], chunks[0].metadata["end_ms"]) == (0, 15000)
    assert "start_ms" not in chunks[-1].metadata


def test_a_quote_gets_the_second_and_the_box_it_was_read_from():
    chunk = chunk_document(clip(), "clip.mp4", "job")[0]
    entity = raw("Van", "DUB 4471", chunk)
    places.locate([entity], [chunk])
    assert (entity.source_location["start_seconds"], entity.source_location["end_seconds"]) == (5.0, 10.0)
    assert entity.source_location["box"] == [0.2, 0.2, 0.3, 0.3] and entity.source_location["reading_items"] == ["ocr-1:4"]


def test_a_transcripts_own_times_are_left_as_they_are():
    chunk = chunk_document(clip(), "clip.mp4", "job")[0]
    entity = raw("Van", "DUB 4471", chunk)
    entity.source_location["start_seconds"] = 1.5
    places.locate([entity], [chunk])
    assert entity.source_location["start_seconds"] == 1.5 and "box" not in entity.source_location


def test_parsed_values_become_entities_that_point_to_their_frame():
    chunk = chunk_document(clip(), "clip.mp4", "job")[0]
    made = {e.name: e for e in places.entities([], [chunk], "clip.mp4")}
    plate = made["Vehicle with plate DUB4471"]
    assert plate.category == "Vehicle" and plate.properties["registration_plate"] == "DUB4471" and plate.source_quote == "DUB 4471"
    assert plate.source_location["start_seconds"] == 5.0 and plate.source_location["box"] == [0.2, 0.2, 0.3, 0.3]
    assert made["+13045550142"].properties["number_e164"] == "+13045550142"
    assert not any("X12Y" in name for name in made)
    dates = [name for name in made if "clock" in name]
    assert dates == ["The clock in the picture starts at 15 Jun 2025, 00:38:05 in clip.mp4", "The clock in the picture ends at 15 Jun 2025, 00:38:15 in clip.mp4"]
    for entity in made.values():
        start = entity.source_location["quote_start_char"]
        assert chunk.text[start:entity.source_location["quote_end_char"]] == entity.source_quote


def test_people_in_the_picture_are_candidates_nobody_is_merged_with():
    chunk = chunk_document(clip(), "clip.mp4", "job")[0]
    named = [raw("Person 1", "Unidentified person 1", chunk), raw("Ray Colter", "filler", chunk_document(clip(extra=1), "c", "j")[0])]
    found = places.entities(named, [chunk, chunk], "clip.mp4")
    people = [e for e in found if e.category == "Person"]
    assert [p.name for p in people] == ["Ray Colter", "Unidentified person 2 in clip.mp4", "Unidentified person 1 in clip.mp4"]
    again = [e for e in places.entities([], [chunk], "clip.mp4") if e.category == "Person"]
    assert places.alone(again[0]) == places.alone(people[1]) != places.alone(people[2])
    kept, _ = _dedup_within_file(people, [])
    resolved, _ = _apply_merges(kept, [(0, 1), (1, 2)])
    assert len(resolved) == 3 and places.alone(people[1]) in {r.id for r in resolved}
    assert places.named_unidentified("Unidentified person 2 in clip.mp4") and not places.named_unidentified("Ray Colter")


def test_consolidation_leaves_them_alone(monkeypatch):
    import asyncio

    import app.pipeline.consolidate_entities as consolidate

    seen = []

    async def ask(entities, relationships):
        seen.extend(e.name for e in entities)
        return entities, relationships, 0
    monkeypatch.setattr(consolidate, "_llm_consolidate", ask)
    chunk = chunk_document(clip(), "clip.mp4", "job")[0]
    people = [e for e in places.entities([raw("Ray Colter", "DUB 4471", chunk)], [chunk], "clip.mp4") if e.category == "Person"]
    kept, _ = asyncio.run(consolidate_entities(people, []))
    assert seen == ["Ray Colter"] and len(kept) == 3


def test_a_document_with_no_reading_is_cut_as_before():
    doc = ExtractedDocument(text="word " * 2000, metadata={"file_type": "txt"})
    chunks = chunk_document(doc, "a.txt", "job")
    assert [(c.start_char, c.end_char) for c in chunks] == split_text(doc.text)
    assert "reading_spans" not in chunks[0].metadata and "start_ms" not in chunks[0].metadata
