"""Which Evidence files hold each phone report (pd-list C): the first upload is the report the case reads, a later
upload of the same report is a copy, and a file identical to one in another case names that case. Synthetic rows on
SQLite through the app."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from postgres.base import Base
from postgres.models.case import Case
from postgres.models.evidence import EvidenceFile
from postgres.models.financial import AdjudicationEvent
from postgres.models.phone_extraction import (PhoneExtraction, PhoneExtractionContainer, PhoneExtractionContainerLink,
                                              PhoneTimestamp)
from postgres.models.user import User
from postgres.session import get_db
from routers import phone_extractions
from routers.phone_extractions import router
from routers.users import get_current_db_user

TABLES = [User.__table__, Case.__table__, EvidenceFile.__table__, PhoneExtractionContainer.__table__,
          PhoneExtraction.__table__, PhoneExtractionContainerLink.__table__, PhoneTimestamp.__table__,
          AdjudicationEvent.__table__]
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


@pytest.fixture()
def world():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True, poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=TABLES)
    Session = sessionmaker(bind=engine, autoflush=False)
    case_id, other_case, user_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with Session() as db:
        db.add(User(id=user_id, email="investigator@example.com", name="Investigator", password_hash="x"))
        db.flush()
        db.add(Case(id=case_id, title="Synthetic", created_by_user_id=user_id, owner_user_id=user_id))
        db.add(Case(id=other_case, title="Other synthetic case", created_by_user_id=user_id, owner_user_id=user_id))
        db.commit()
    app = FastAPI()
    app.include_router(router)

    def override_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_db_user] = lambda: Session().get(User, user_id)
    with patch.object(phone_extractions, "authorize_case", lambda *a: None):
        with TestClient(app) as client:
            yield client, Session, case_id, other_case
    engine.dispose()


def evidence(db, case_id, name, duplicate_of=None):
    f = EvidenceFile(id=uuid.uuid4(), case_id=case_id, original_filename=name, stored_path="s/" + name, size=1,
                     sha256="e" * 64, status="processed", is_duplicate=duplicate_of is not None,
                     duplicate_of_id=duplicate_of)
    db.add(f)
    db.flush()
    return f.id


def container(db, case_id, name, file_id, minutes):
    c = PhoneExtractionContainer(case_id=case_id, evidence_file_id=file_id, container_kind="zip", stored_path="p/" + name,
                                 original_name=name, size_bytes=1, sha256="a" * 64, md5="b" * 32,
                                 intake_outcome="readable", classification={}, received_at=T0 + timedelta(minutes=minutes))
    db.add(c)
    db.flush()
    return c.id


def test_first_upload_reads_the_report_a_later_upload_is_a_copy_and_a_file_from_another_case_names_it(world):
    client, Session, case_id, other_case = world
    with Session() as db:
        elsewhere = evidence(db, other_case, "PH3.zip")
        first_file = evidence(db, case_id, "PH3.zip", duplicate_of=elsewhere)
        copy_file = evidence(db, case_id, "PH3 (1).zip")
        first = container(db, case_id, "PH3.zip", first_file, 0)
        second = container(db, case_id, "PH3 (1).zip", copy_file, 5)
        job = uuid.uuid4()
        ext = PhoneExtraction(case_id=case_id, report_set_sha256="f" * 64, first_container_id=first, form="zip",
                              capture_state="captured", standing="active", capture_code_version="t", flags={},
                              record_count=3, file_count=1, engine_job_id=job)
        db.add(ext)
        db.flush()
        # the engine links every upload of the report to its one reading, the first included
        db.add(PhoneExtractionContainerLink(extraction_id=ext.id, container_id=second, root_path=""))
        db.commit()
        ext_id = ext.id
    body = client.get("/api/phone-extractions", params={"case_id": str(case_id)}).json()
    assert len(body) == 1
    row = body[0]
    assert row["id"] == str(ext_id)
    assert row["engine_job_id"] == str(job)
    assert row["evidence_files"] == [
        {"evidence_file_id": str(first_file), "name": "PH3.zip", "first": True, "added_choices": None,
         "same_file_in_case": {"case_id": str(other_case), "title": "Other synthetic case"}},
        {"evidence_file_id": str(copy_file), "name": "PH3 (1).zip", "first": False, "added_choices": None,
         "same_file_in_case": None},
    ]


def test_a_report_with_no_evidence_file_lists_none(world):
    client, Session, case_id, _ = world
    with Session() as db:
        c = container(db, case_id, "server-folder", None, 0)
        db.add(PhoneExtraction(case_id=case_id, report_set_sha256="9" * 64, first_container_id=c, form="folder",
                               capture_state="capturing", standing="active", capture_code_version="t", flags={}))
        db.commit()
    row = client.get("/api/phone-extractions", params={"case_id": str(case_id)}).json()[0]
    assert row["evidence_files"] == []
    assert row["engine_job_id"] is None


def test_the_other_case_is_not_named_to_someone_who_cannot_view_it(world):
    client, Session, case_id, other_case = world
    with Session() as db:
        elsewhere = evidence(db, other_case, "PH3.zip")
        mine = evidence(db, case_id, "PH3.zip", duplicate_of=elsewhere)
        c = container(db, case_id, "PH3.zip", mine, 0)
        db.add(PhoneExtraction(case_id=case_id, report_set_sha256="8" * 64, first_container_id=c, form="zip",
                               capture_state="captured", standing="active", capture_code_version="t", flags={}))
        db.commit()
    with patch.object(phone_extractions, "_can_view", lambda db, c, u: c != other_case):
        row = client.get("/api/phone-extractions", params={"case_id": str(case_id)}).json()[0]
    assert row["evidence_files"][0]["same_file_in_case"] == {"case_id": str(other_case), "title": None}


def test_choices_given_when_adding_are_stored_on_the_upload_and_listed_with_it(world):
    client, Session, case_id, _ = world
    with Session() as db:
        f = evidence(db, case_id, "PH7.zip")
        c = container(db, case_id, "PH7.zip", f, 0)
        db.add(PhoneExtraction(case_id=case_id, report_set_sha256="7" * 64, first_container_id=c, form="zip",
                               capture_state="capturing", standing="active", capture_code_version="t", flags={}))
        db.commit()
    r = client.put("/api/phone-extractions/add-choices", json={
        "case_id": str(case_id), "evidence_file_id": str(f), "label": "  Galaxy   A14 ", "owner_name": "Priya Halloran",
        "read_mentions": True})
    assert r.status_code == 200, r.text
    assert r.json() == {"label": "Galaxy A14", "owner_name": "Priya Halloran", "read_mentions": True,
                        "user_name": "Investigator", "at": r.json()["at"], "applied": None}
    row = client.get("/api/phone-extractions", params={"case_id": str(case_id)}).json()[0]
    assert row["evidence_files"][0]["added_choices"]["owner_name"] == "Priya Halloran"
    # a file of another case is refused
    other = client.put("/api/phone-extractions/add-choices", json={
        "case_id": str(uuid.uuid4()), "evidence_file_id": str(f), "label": "x"})
    assert other.status_code == 404


def test_add_terms_state_the_measured_rate_and_the_limits():
    from services.mentions.model_reader import estimate
    from routers.phone_extractions import add_terms
    body = add_terms(user=None)
    assert body["per_thousand"] == estimate(1000)
    assert (body["auto_usd"], body["auto_seconds"]) == (1.0, 600)
