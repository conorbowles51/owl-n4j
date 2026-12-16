"""Image search across a case: by words, by a picture, and copies whose own data differs."""
from __future__ import annotations

import base64
from datetime import datetime, timezone
from uuid import uuid4

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import routers.evidence_readings as routes
from postgres.base import Base
from postgres.models.evidence import EvidenceDocumentText, EvidenceFile, EvidenceFolder
from postgres.models.reading import EvidenceImageVector, EvidenceReading, EvidenceReadingLayer, EvidenceReadingReview
from postgres.session import get_db
from routers.users import get_current_db_user
from services.readings import picture_search, store
from services.readings.reading_format import anchor, layer, producer, reading

TABLES = [m.__table__ for m in (EvidenceFolder, EvidenceFile, EvidenceDocumentText, EvidenceReading, EvidenceReadingLayer,
                                EvidenceImageVector, EvidenceReadingReview)]
MODEL = "d" * 64


def unit(*numbers):
    one = np.array(numbers, dtype=np.float32)
    return one / np.linalg.norm(one)


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=TABLES)
    with sessionmaker(engine)() as session:
        yield session


def keep(db, case_id, name, vectors, *, phash="00ff00ff00ff00ff", model=MODEL, facts=(), sha=None, deleted=False):
    """One file read: ``vectors`` is [(frame_ms or None, vector)]."""
    row = EvidenceFile(id=uuid4(), case_id=case_id, original_filename=name, stored_path=name, sha256=sha or uuid4().hex * 2, size=1,
                       deleted_at=datetime.now(timezone.utc) if deleted else None)
    db.add(row)
    db.flush()
    items = [{"anchor": anchor(start_ms=ms, end_ms=ms + 5000, frame_ms=ms) if ms is not None else {"whole": True}, "phash": phash,
              "vector": base64.b64encode(v.astype("<f2").tobytes()).decode()} for ms, v in vectors]
    told = [{"anchor": {"whole": True}, "field": "time", "name": key, "source": "exif", "printed": value} for key, value in facts]
    store.save(db, row, reading({"kind": "video" if vectors[0][0] is not None else "image", "true_type": "image/jpeg", "name": name},
                                [layer("embedding", 1, producer("model", "siglip", digest=model), items),
                                 layer("metadata", 1, producer("program", "exiftool"), told)], []), "")
    return row


@pytest.fixture
def case(db):
    case_id = uuid4()
    files = {
        "car": keep(db, case_id, "car.jpg", [(None, unit(1, 0, 0))]),
        "clip": keep(db, case_id, "clip.mp4", [(0, unit(0, 1, 0)), (5000, unit(0.9, 0.1, 0)), (10000, unit(0.7, 0.7, 0))]),
        "dog": keep(db, case_id, "dog.jpg", [(None, unit(0, 0, 1))]),
        "old": keep(db, case_id, "old.jpg", [(None, unit(1, 0, 0))], model="e" * 64),
        "gone": keep(db, case_id, "gone.jpg", [(None, unit(1, 0, 0))], deleted=True),
    }
    keep(db, uuid4(), "other case.jpg", [(None, unit(1, 0, 0))])
    return case_id, files


def test_words_rank_files_by_their_closest_picture_and_say_what_was_left_out(db, case, monkeypatch):
    case_id, files = case
    monkeypatch.setattr(picture_search, "words_as_vector", lambda words: (unit(1, 0, 0), MODEL))
    found = picture_search.by_words(db, case_id, "a car", limit=10)
    assert [(r["name"], r["ms"]) for r in found["results"]] == [("car.jpg", None), ("clip.mp4", 5000), ("dog.jpg", None)]
    assert found["results"][1]["moments"] == [0, 5000, 10000]
    assert (found["total"], found["compared"], found["not_compared"]) == (3, 5, 1)
    assert [r["name"] for r in picture_search.by_words(db, case_id, "a car", limit=1, offset=1)["results"]] == ["clip.mp4"]


def test_more_like_this_uses_the_still_nearest_the_moment_and_leaves_its_own_file_out(db, case):
    case_id, files = case
    found = picture_search.by_picture(db, case_id, files["clip"].id, 5200, limit=10)
    assert found["like_ms"] == 5000
    assert [r["name"] for r in found["results"]] == ["car.jpg", "dog.jpg"]
    with pytest.raises(picture_search.SearchUnavailable):
        picture_search.by_picture(db, case_id, files["gone"].id, None, limit=10)


def test_copies_need_the_fingerprint_and_the_model_to_agree_and_show_where_their_data_differs(db):
    case_id = uuid4()
    first = keep(db, case_id, "a.jpg", [(None, unit(1, 0, 0))], phash="00ff00ff00ff00ff", facts=[("ExifIFD:DateTimeOriginal", "2025:06:14 23:41:07"), ("Make", "X")])
    keep(db, case_id, "b.jpg", [(None, unit(0.99, 0.05, 0))], phash="00ff00ff00ff00fe", facts=[("DateTimeOriginal", "2025:06:15 09:00:00"), ("Make", "X")])
    keep(db, case_id, "wall.jpg", [(None, unit(0, 1, 0))], phash="00ff00ff00ff00ff")
    keep(db, case_id, "far.jpg", [(None, unit(1, 0, 0))], phash="ff00ff00ff00ff00")
    keep(db, case_id, "still.mp4", [(0, unit(1, 0, 0))])
    found = picture_search.copies(db, case_id)
    assert (found["compared"], found["clipped"]) == (4, False)
    [group] = found["groups"]
    assert [f["name"] for f in group["files"]] == ["a.jpg", "b.jpg"] and not group["same_bytes"]
    [apart] = group["differ"]
    assert apart["name"] == "DateTimeOriginal"
    assert {"evidence_id": str(first.id), "printed": "2025:06:14 23:41:07"} in apart["values"]


@pytest.fixture
def client(db, monkeypatch):
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_db_user] = lambda: type("U", (), {"id": uuid4(), "name": "A", "email": "a@x"})()
    monkeypatch.setattr(routes, "authorize_case_view", lambda db, case_id, user: case_id)
    return TestClient(app)


def test_the_routes_say_why_a_search_cannot_run(client, case, monkeypatch):
    case_id, files = case
    monkeypatch.delenv("LOUPE_READERS_URL", raising=False)
    assert client.get("/api/evidence-readings/pictures/status", params={"case_id": str(case_id)}).json() == {"pictures": 6, "files": 4, "by_words": False}
    refused = client.get("/api/evidence-readings/pictures/search", params={"case_id": str(case_id), "q": "a car"})
    assert refused.status_code == 409 and "not set up" in refused.json()["detail"]
    assert client.get("/api/evidence-readings/pictures/search", params={"case_id": str(case_id)}).status_code == 422
    monkeypatch.setenv("LOUPE_READERS_URL", "http://127.0.0.1:9")
    down = client.get("/api/evidence-readings/pictures/search", params={"case_id": str(case_id), "q": "a car"})
    assert down.status_code == 409 and "did not answer" in down.json()["detail"]
    like = client.get("/api/evidence-readings/pictures/search", params={"case_id": str(case_id), "like": str(files["car"].id)})
    assert like.json()["results"][0]["name"] == "clip.mp4"
