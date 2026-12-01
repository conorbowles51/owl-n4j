"""Reading a phone report again with the current reader (services/phone/read_again.py, lx-phonecheck).

The earlier reading is replaced through the case decision ledger and kept; a reading holding a person's decision a
new reading would not carry is not read again; every reading of one report keeps the phone's number and name.
Synthetic data only.
"""
import pathlib
import re
import uuid

import pytest
from sqlalchemy import text

from tests.phone_pg import fld, fresh_engine, make_case, make_extraction, model, needs_template

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_the_backend_names_the_engine_reader_version():
    from services.phone import read_again
    src = (ROOT / "evidence-engine" / "app" / "phone" / "capture.py").read_text()
    assert re.search(r'^CAPTURE_CODE_VERSION = "([^"]+)"', src, re.M).group(1) == read_again.CURRENT_READER


def _records():
    return [(1, None, 1, model("SMS", [fld("Body", ("String", "hello"))]))]


def _reading(conn, case_id, *, state="captured_incomplete", version="phone-capture-1", standing="active",
             same_as=None, flags=None):
    ext = make_extraction(conn, case_id, _records(), label="Apple_iPhone", capture_state=state, standing=standing)
    conn.execute(text("UPDATE phone_extractions SET capture_code_version = :v, record_count = 1, "
                      "flags = CAST(:f AS jsonb) WHERE id = :e"),
                 {"v": version, "e": ext, "f": __import__("json").dumps(flags or {})})
    if same_as is not None:
        conn.execute(text("UPDATE phone_extractions SET report_set_sha256 = (SELECT report_set_sha256 FROM "
                          "phone_extractions WHERE id = :o) WHERE id = :e"), {"o": same_as, "e": ext})
    return ext


def _decision(conn, case_id, subject, decision="set_phone_device_zone", after=None):
    conn.execute(text(
        "INSERT INTO adjudications (id, case_id, subject_type, subject_id, subject_sequence, decision, reason, "
        "reason_kind, before, after, actor_name, actor_email, created_at) VALUES (:i, :c, 'phone_extraction', :s, "
        "(SELECT count(*) + 1 FROM adjudications WHERE subject_id = :s), :d, 'synthetic', 'typed', "
        "CAST('{\"v\": null}' AS jsonb), CAST(:a AS jsonb), 'A Person', 'person@x.test', now())"),
        {"i": uuid.uuid4(), "c": case_id, "s": subject, "d": decision,
         "a": __import__("json").dumps(after or {"v": "x"})})


@needs_template
def test_two_readings_of_one_report_keep_one_number_and_the_name_a_person_gave():
    from services.phone.readings import phone_labels
    with fresh_engine() as engine, engine.begin() as conn:
        case_id = make_case(conn)
        first = _reading(conn, case_id)
        other = _reading(conn, case_id, state="captured")
        again = _reading(conn, case_id, version="phone-capture-2", standing="pending", same_as=first)
        labels = phone_labels(conn, case_id)
        assert labels[str(first)] == labels[str(again)] == "Phone 1"
        assert labels[str(other)] == "Phone 2"
        _decision(conn, case_id, first, decision="set_phone_label", after={"label": "Work phone"})
        labels = phone_labels(conn, case_id)
        assert labels[str(first)] == labels[str(again)] == "Work phone"


@needs_template
def test_only_a_partly_read_reading_by_an_earlier_reader_without_person_decisions_can_be_read_again():
    from services.phone import read_again
    with fresh_engine() as engine, engine.begin() as conn:
        case_id = make_case(conn)
        partly = _reading(conn, case_id)
        whole = _reading(conn, case_id, state="captured")
        current = _reading(conn, case_id, version=read_again.CURRENT_READER)
        assert read_again.check(conn, partly) == {"can": True, "why": None, "not_carried": {}}
        assert read_again.check(conn, whole)["why"] == read_again.NOT_PARTLY_READ
        assert read_again.check(conn, current)["why"] == read_again.SAME_READER
        _decision(conn, case_id, partly, decision="set_phone_label", after={"label": "Work phone"})
        assert read_again.check(conn, partly)["can"] is True  # the name is carried (phone_labels)
        _decision(conn, case_id, partly)
        verdict = read_again.check(conn, partly)
        assert verdict["can"] is False and verdict["not_carried"] == {"phone settings and decisions": 1}
        assert "1 phone settings and decisions" in verdict["why"] and "nothing is lost" in verdict["why"]
        req = read_again.job_request(conn, partly, None)
        assert req["reads_again_extraction_id"] == str(partly)
        assert req["request_id"] == read_again.job_request(conn, partly, None)["request_id"]


@needs_template
def test_a_ready_re_read_replaces_the_earlier_reading_which_is_kept():
    from sqlalchemy.orm import Session
    from services.phone import read_again
    with fresh_engine() as engine:
        with engine.begin() as conn:
            case_id = make_case(conn)
            prev = _reading(conn, case_id, flags={"incomplete_source": {"line": 1553474}})
            new = _reading(conn, case_id, state="captured", version="phone-capture-2", standing="pending",
                           same_as=prev, flags={"reads_again": {"extraction_id": str(prev)}})
            before = conn.execute(text("SELECT count(*) FROM phone_records WHERE extraction_id = :e"),
                                  {"e": prev}).scalar()
        with Session(engine) as session:
            assert read_again.retire_earlier(session) == [{"extraction_id": str(new), "replaced": str(prev)}]
        with engine.connect() as conn:
            rows = dict(conn.execute(text("SELECT id::text, standing::text FROM phone_extractions WHERE case_id = :c"),
                                     {"c": case_id}).fetchall())
            assert rows == {str(prev): "superseded", str(new): "active"}
            assert conn.execute(text("SELECT supersedes_id FROM phone_extractions WHERE id = :e"),
                                {"e": new}).scalar() == prev
            assert conn.execute(text("SELECT count(*) FROM phone_records WHERE extraction_id = :e"),
                                {"e": prev}).scalar() == before == 1
            actor, reason, kind = conn.execute(text(
                "SELECT actor_name, reason, reason_kind FROM adjudications WHERE subject_id = :e AND decision = "
                "'supersede_phone_extraction'"), {"e": prev}).one()
            assert actor == "system: phone reader re-read" and kind == "standard"
            assert "line 1,553,474" in reason and "The earlier reading is kept" in reason
        with Session(engine) as session:  # nothing left to do
            assert read_again.retire_earlier(session) == []


@needs_template
def test_a_re_read_waits_when_the_earlier_reading_gained_a_person_decision():
    from sqlalchemy.orm import Session
    from services.phone import read_again
    with fresh_engine() as engine:
        with engine.begin() as conn:
            case_id = make_case(conn)
            prev = _reading(conn, case_id)
            new = _reading(conn, case_id, state="captured", version="phone-capture-2", standing="pending",
                           same_as=prev, flags={"reads_again": {"extraction_id": str(prev)}})
            _decision(conn, case_id, prev)
        with Session(engine) as session:
            out = read_again.retire_earlier(session)
        assert out[0]["extraction_id"] == str(new) and "1 phone settings and decisions" in out[0]["held"]
        with engine.connect() as conn:
            rows = dict(conn.execute(text("SELECT id::text, standing::text FROM phone_extractions WHERE case_id = :c"),
                                     {"c": case_id}).fetchall())
            assert rows == {str(prev): "active", str(new): "pending"}
            held = conn.execute(text("SELECT flags->'reads_again'->>'held' FROM phone_extractions WHERE id = :e"),
                                {"e": new}).scalar()
            assert "Both readings are kept" in held
