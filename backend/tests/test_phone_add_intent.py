"""A phone report's add choices applied once it is read (pd-list B): through the person's own decision paths, each
once, and the message reading started only within $1 and 10 minutes (COMMON rule 7). Synthetic rows on SQLite."""
from __future__ import annotations

import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from postgres.base import Base
from postgres.models.case import Case
from postgres.models.evidence import EvidenceFile
from postgres.models.user import User
from services.phone import add_intent, corrections


@pytest.fixture()
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True, poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[User.__table__, Case.__table__, EvidenceFile.__table__])
    Session = sessionmaker(bind=engine, autoflush=False)
    with Session() as s:
        yield s
    engine.dispose()


def world(db):
    user = User(id=uuid.uuid4(), email="investigator@example.com", name="Investigator", password_hash="x")
    db.add(user)
    db.flush()
    case = Case(id=uuid.uuid4(), title="Synthetic", created_by_user_id=user.id, owner_user_id=user.id)
    db.add(case)
    db.flush()
    f = EvidenceFile(id=uuid.uuid4(), case_id=case.id, original_filename="PH7.zip", stored_path="s", size=1,
                     sha256="e" * 64, status="processed")
    db.add(f)
    db.commit()
    return user, case.id, f.id


def test_choices_are_applied_once_in_the_person_s_name_with_the_reason_saying_when(db):
    user, case_id, file_id = world(db)
    intent = add_intent.record(db, case_id=case_id, evidence_file_id=file_id, user=user, label="Galaxy A14",
                               owner_name="Priya Halloran", read_mentions=True)
    calls, started = [], []
    with patch.object(corrections, "set_label", lambda db, **kw: calls.append(("label", kw))), \
            patch.object(corrections, "set_owner", lambda db, **kw: calls.append(("owner", kw))):
        stored = db.get(EvidenceFile, file_id).metadata_["phone_intent"]
        applied = add_intent.apply_one(db, file_id=file_id, case_id=case_id, extraction_id="ext7", intent=stored,
                                       mentions_start=lambda *a: started.append(a), texts_count=600)
    assert intent["applied"] is None
    assert [c[0] for c in calls] == ["label", "owner"]
    assert calls[0][1]["label"] == "Galaxy A14" and calls[1][1]["owner_name"] == "Priya Halloran"
    assert calls[0][1]["reason"] == "Given by Investigator when the phone report was added."
    assert calls[0][1]["actor"].user_id == user.id or str(calls[0][1]["actor"].user_id) == str(user.id)
    assert applied["label"] == applied["owner_name"] == "applied"
    assert applied["mentions"] == "started" and len(started) == 1
    # written back, so the sweep never repeats it, and a later change is refused
    assert db.get(EvidenceFile, file_id).metadata_["phone_intent"]["applied"]["mentions"] == "started"
    with pytest.raises(add_intent.IntentError):
        add_intent.record(db, case_id=case_id, evidence_file_id=file_id, user=user, label="Other")


def test_a_reading_above_one_dollar_or_ten_minutes_waits_for_a_person(db):
    user, case_id, file_id = world(db)
    add_intent.record(db, case_id=case_id, evidence_file_id=file_id, user=user, read_mentions=True)
    stored = db.get(EvidenceFile, file_id).metadata_["phone_intent"]
    started = []
    # 10,000 messages: about 12 minutes at the measured rate, above the 10-minute limit
    applied = add_intent.apply_one(db, file_id=file_id, case_id=case_id, extraction_id="ext7", intent=stored,
                                   mentions_start=lambda *a: started.append(a), texts_count=10_000)
    assert applied["mentions"] == "waiting" and started == []
    assert applied["mentions_estimate"]["seconds"] > 600
    assert "label" not in applied and "owner_name" not in applied


def test_a_refused_choice_is_kept_with_why(db):
    user, case_id, file_id = world(db)
    add_intent.record(db, case_id=case_id, evidence_file_id=file_id, user=user, owner_name="Priya Halloran")
    stored = db.get(EvidenceFile, file_id).metadata_["phone_intent"]

    def refuse(db, **kw):
        raise corrections.CorrectionError("That phone is not in this case.")
    with patch.object(corrections, "set_owner", refuse):
        applied = add_intent.apply_one(db, file_id=file_id, case_id=case_id, extraction_id="ext7", intent=stored)
    assert applied["owner_name"] == "not applied: That phone is not in this case."


def test_names_are_trimmed_and_limited(db):
    user, case_id, file_id = world(db)
    with pytest.raises(add_intent.IntentError):
        add_intent.record(db, case_id=case_id, evidence_file_id=file_id, user=user, label="x" * 201)
    assert add_intent.record(db, case_id=case_id, evidence_file_id=file_id, user=user, label="   ")["label"] is None
