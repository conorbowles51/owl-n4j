"""Readings kept as made, a person's corrections beside them, and the corrected words in the text that search reads."""
from __future__ import annotations

import base64
from uuid import uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import routers.evidence_readings as routes
from postgres.base import Base
from postgres.models.evidence import EvidenceDocumentText, EvidenceFile, EvidenceFolder
from postgres.models.reading import (
    EvidenceImageVector, EvidenceReading, EvidenceReadingLayer, EvidenceReadingReview)
from postgres.session import get_db
from routers.users import get_current_db_user
from services.readings import store
from services.readings.reading_format import ReadingError, TextBuilder, anchor, layer, producer, reading

TABLES = [m.__table__ for m in (EvidenceFolder, EvidenceFile, EvidenceDocumentText, EvidenceReading, EvidenceReadingLayer,
                                EvidenceImageVector, EvidenceReadingReview)]


def clip(second="DUB 4471 at 23:41"):
    """A clip with two printed lines, as the reader gives it."""
    made = producer("program", "pp-ocr", version="5")
    lines = [{"text": "06/15/2025 00:38:05", "anchor": anchor(start_ms=0, end_ms=5000, frame_ms=0, box=[0.1, 0.9, 0.4, 0.95])},
             {"text": second, "anchor": anchor(start_ms=5000, end_ms=9000, frame_ms=5000, box=[0.2, 0.5, 0.3, 0.6]),
              "parsed": [{"type": "time", "value": "23:41", "printed": "23:41"}] if "23:41" in second else []}]
    vector = {"anchor": anchor(start_ms=0, end_ms=5000, frame_ms=0), "phash": "00ff00ff00ff00ff",
              "vector": base64.b64encode(np.ones(4, dtype="<f2").tobytes()).decode()}
    printed = layer("ocr", 1, made, lines)
    b = TextBuilder()
    b.add("Text in the picture\n")
    for item in printed["items"]:
        b.add(item["text"], item["id"])
        b.add("\n")
    found = reading({"kind": "video", "true_type": "video/mp4", "name": "a.mp4"},
                    [printed, layer("embedding", 1, producer("model", "siglip", digest="d" * 64), [vector])], b.anchors)
    return found, b.text


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=TABLES)
    with sessionmaker(engine)() as session:
        yield session


@pytest.fixture
def file(db):
    row = EvidenceFile(id=uuid4(), case_id=uuid4(), original_filename="a.mp4", stored_path="a.mp4", sha256="a" * 64, size=1)
    db.add(row)
    db.flush()
    return row


def kept(db, file, **kw):
    found, text = clip(**kw)
    row = store.save(db, file, found, text)
    stored = db.get(EvidenceDocumentText, file.id)
    if stored is None:
        db.add(EvidenceDocumentText(evidence_file_id=file.id, content=text, content_sha256="x",
                                    character_count=len(text), source_locations=[{"start_char": 0, "end_char": len(text)}]))
    db.flush()
    return found, text, row


def say(db, file, item, verdict, words=None):
    return store.review(db, file, item, verdict, said_words=words, actor_id=None, actor_name="Pat")


def test_the_same_reading_again_is_kept_once_and_a_new_one_leaves_the_old(db, file):
    _, _, first = kept(db, file)
    assert kept(db, file)[2].id == first.id
    _, _, second = kept(db, file, second="DUB 4472")
    rows = db.scalars(select(EvidenceReading)).all()
    assert len(rows) == 2 and [r.id for r in rows if r.current] == [second.id]
    assert store.view(db, file.id)["readings"] == 2


def test_vectors_are_kept_apart_and_only_for_the_current_reading(db, file):
    kept(db, file)
    _, _, second = kept(db, file, second="other")
    vectors = db.scalars(select(EvidenceImageVector)).all()
    assert [(v.reading_id, v.frame_ms, v.phash, len(v.vector)) for v in vectors] == [(second.id, 0, "00ff00ff00ff00ff", 8)]
    assert "vector" not in store.view(db, file.id)["layers"][1]["items"][0]


def test_a_reading_with_faults_is_refused(db, file):
    found, text = clip()
    found["layers"][0]["items"][0]["anchor"] = {}
    with pytest.raises(ReadingError):
        store.save(db, file, found, text)


def test_only_the_corrected_words_are_searched_and_the_reading_stays(db, file):
    found, text, _ = kept(db, file)
    item = say(db, file, "ocr-1:2", "correct", "DUB 4477 at 23:41 and more")
    assert item["text"] == "DUB 4471 at 23:41" and item["review"]["words"].startswith("DUB 4477")
    stored = db.get(EvidenceDocumentText, file.id)
    assert "4477" in stored.content and "4471" not in stored.content
    assert stored.character_count == len(stored.content) == stored.source_locations[0]["end_char"]
    assert "4471" in store.current(db, file.id).text
    say(db, file, "ocr-1:2", "withdraw")
    assert db.get(EvidenceDocumentText, file.id).content == text
    assert [r["verdict"] for r in store.history(db, file.id, "ocr-1:2")] == ["corrected", "withdrawn"]


def test_anchors_after_a_correction_still_hold(db, file):
    found, text, _ = kept(db, file)
    say(db, file, "ocr-1:1", "correct", "06/15/2025 00:38:05 and a longer line")
    said = store.reviews(db, file.id)
    new, anchors = store.with_corrections(found, text, said)
    spans = {a["item"]: new[a["start_char"]:a["end_char"]] for a in anchors}
    assert spans == {"ocr-1:1": "06/15/2025 00:38:05 and a longer line", "ocr-1:2": "DUB 4471 at 23:41"}


def test_a_file_read_again_is_processed_with_the_correction(db, file):
    found, text, _ = kept(db, file)
    say(db, file, "ocr-1:2", "correct", "DUB 4477 at 23:47")
    new, used = store.corrected_for_processing(db, file.id, found, text)
    item = used["layers"][0]["items"][1]
    assert "4477" in new and item["text"] == "DUB 4477 at 23:47"
    assert [v["value"] for v in item["parsed"] if v["type"] == "time"] == ["23:47"]
    assert found["layers"][0]["items"][1]["text"] == "DUB 4471 at 23:41"


def test_a_correction_whose_item_is_gone_is_shown_as_made_on_an_earlier_reading(db, file):
    kept(db, file)
    say(db, file, "ocr-1:2", "correct", "DUB 4477")
    kept(db, file, second="nothing like it")
    shown = store.view(db, file.id)
    assert shown["earlier_reviews"][0]["review"]["words"] == "DUB 4477"
    assert all("review" not in i for i in shown["layers"][0]["items"])


def test_what_cannot_be_saved_is_refused_in_words(db, file):
    kept(db, file)
    for verdict, words in [("correct", "  "), ("correct", "x" * 10_001), ("guess", None)]:
        with pytest.raises(store.ReviewRefused):
            say(db, file, "ocr-1:1", verdict, words)
    with pytest.raises(LookupError):
        say(db, file, "ocr-9:1", "confirm")


def test_the_same_words_as_a_correction_is_a_confirmation(db, file):
    kept(db, file)
    assert say(db, file, "ocr-1:1", "correct", "06/15/2025 00:38:05")["review"]["verdict"] == "confirmed"


def test_the_routes_show_review_and_refuse(db, file, monkeypatch):
    kept(db, file)
    db.commit()
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_db_user] = lambda: type("U", (), {"id": None, "name": "Pat", "email": "p@x"})()
    asked = []
    monkeypatch.setattr(routes, "authorize_case", lambda db, case, user, permission: asked.append(permission))
    monkeypatch.setattr(routes, "authorize_case_edit", lambda db, case, user: asked.append("edit"))
    client = TestClient(app)
    base = f"/api/evidence-readings/{file.id}"
    assert client.get(base).json()["reading"]["layers"][0]["items"][0]["text"] == "06/15/2025 00:38:05"
    assert client.post(f"{base}/items/ocr-1:1/review", json={"verdict": "confirm"}).json()["item"]["review"]["by"] == "Pat"
    assert client.post(f"{base}/items/ocr-1:1/review", json={"verdict": "correct", "words": ""}).status_code == 422
    assert client.post(f"{base}/items/ocr-7:1/review", json={"verdict": "confirm"}).status_code == 404
    assert client.get(f"/api/evidence-readings/{uuid4()}").status_code == 404
    assert asked == [("case", "view"), "edit", "edit", "edit"]


def test_a_correction_moves_the_places_word_search_opens_at(db, file):
    found, text, _ = kept(db, file)
    stored = db.get(EvidenceDocumentText, file.id)
    second = found["text_anchors"][1]
    stored.source_locations = [{"kind": "video", "start_char": 0, "end_char": len(text)},
                               {"kind": "moment", "item": "ocr-1:2", "start_seconds": 5.0, "start_char": second["start_char"], "end_char": second["end_char"]}]
    db.flush()
    say(db, file, "ocr-1:1", "correct", "06/15/2025 00:38:05 as printed")
    from services.evidence_text_search_service import _hit
    at = stored.content.index("DUB 4471")
    hit = _hit(file.id, stored.content, stored.source_locations, at, at + 8)
    assert hit["start_seconds"] == 5.0 and stored.source_locations[0]["end_char"] == len(stored.content)
