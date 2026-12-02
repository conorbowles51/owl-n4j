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
        # capture order: one transaction gives every row the same now(), so the order would fall to random ids
        for minutes, ext in enumerate((first, other, again)):
            conn.execute(text("UPDATE phone_extractions SET created_at = now() + make_interval(mins => :m) "
                              "WHERE id = :e"), {"m": minutes, "e": ext})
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
def test_a_ready_re_read_replaces_the_earlier_reading_which_is_kept(monkeypatch):
    from sqlalchemy.orm import Session
    from services.phone import read_again
    monkeypatch.setattr(read_again, "interpreted", lambda conn, e: True)
    with fresh_engine() as engine:
        with engine.begin() as conn:
            case_id = make_case(conn)
            prev = _reading(conn, case_id, flags={"incomplete_source": {"line": 1553474}})
            new = _reading(conn, case_id, state="captured", version="phone-capture-2", standing="pending",
                           same_as=prev, flags={"reads_again": {"extraction_id": str(prev)}})
            before = conn.execute(text("SELECT count(*) FROM phone_records WHERE extraction_id = :e"),
                                  {"e": prev}).scalar()
        with Session(engine) as session:
            none = {"machine_texts": 0, "machine_texts_left": 0, "translations": 0, "translations_left": 0}
            assert read_again.retire_earlier(session) == [
                {"extraction_id": str(new), "replaced": str(prev), "carried": none}]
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


@needs_template
def test_a_re_read_stays_pending_until_it_is_interpreted():
    # Made current before its interpretation, the phone would show no conversations for minutes and the automatic
    # transcription pass would queue every voice note again.
    from sqlalchemy.orm import Session
    from services.phone import read_again
    with fresh_engine() as engine:
        with engine.begin() as conn:
            case_id = make_case(conn)
            prev = _reading(conn, case_id)
            new = _reading(conn, case_id, state="captured", version="phone-capture-2", standing="pending",
                           same_as=prev, flags={"reads_again": {"extraction_id": str(prev)}})
        with Session(engine) as session:
            assert read_again.retire_earlier(session) == []
        with engine.connect() as conn:
            assert read_again.interpreted(conn, new) is False
            rows = dict(conn.execute(text("SELECT id::text, standing::text FROM phone_extractions WHERE case_id = :c"),
                                     {"c": case_id}).fetchall())
            assert rows == {str(prev): "active", str(new): "pending"}


def _file_row(conn, ext, ordinal, sha):
    from services.phone import ids
    uid = ids.file_uid(ext, 0, ordinal)
    conn.execute(text(
        "INSERT INTO phone_files (extraction_id, document_index, ordinal, file_uid, local_path, tags, outcome, body, "
        "disk_relpath, disk_sha256) VALUES (:e, 0, :o, :f, :lp, 'Audio', 'no_hash', '{}'::jsonb, :d, :s)"),
        {"e": ext, "o": ordinal, "f": uid, "lp": "files/Audio/v%d.opus" % ordinal, "d": "v%d" % ordinal, "s": sha})
    return uid


def _event(conn, case_id, ext, ordinal, body):
    from services.phone import ids
    rec = ids.record_uid(ext, 0, ordinal)
    ev = uuid.uuid5(rec, "comm")
    conn.execute(text(
        "INSERT INTO phone_comm_events (case_id, extraction_id, document_index, ordinal, record_uid, event_uid, "
        "locator, model_type, kind, direction, interpretation_level, generation, body) VALUES (:c, :e, 0, :o, :r, :ev, "
        "'x', 'InstantMessage', 'message', 'incoming', 'applied_unconfirmed', 1, :b)"),
        {"c": case_id, "e": ext, "o": ordinal, "r": rec, "ev": ev, "b": body})
    conn.execute(text("INSERT INTO phone_interpretation_state (case_id, extraction_id, generation, status) VALUES "
                      "(:c, :e, 1, 'done') ON CONFLICT (extraction_id) DO NOTHING"), {"c": case_id, "e": ext})
    return ev


def _machine(conn, case_id, ext, file_uid, words):
    i = uuid.uuid4()
    conn.execute(text(
        "INSERT INTO phone_derived_texts (id, case_id, extraction_id, file_uid, kind, state, text, model, "
        "model_version, provider, created_at, finished_at) VALUES (:i, :c, :e, :f, 'transcript', 'done', :t, "
        "'Whisper', 'base', 'local', now() - interval '2 days', now() - interval '2 days')"),
        {"i": i, "c": case_id, "e": ext, "f": file_uid, "t": words})
    return i


def _translation(conn, case_id, ext, source_type, key, source_text):
    from services.phone.translate import sha256_text
    conn.execute(text(
        "INSERT INTO phone_translations (id, case_id, extraction_id, source_type, source_key, state, outcome, "
        "source_sha256, text, model, provider, automatic, created_at, finished_at) VALUES (:i, :c, :e, :st, :k, "
        "'done', 'translated', :s, 'in English', 'opus-mt-es-en', 'local', true, now() - interval '2 days', "
        "now() - interval '2 days')"),
        {"i": uuid.uuid4(), "c": case_id, "e": ext, "st": source_type, "k": key, "s": sha256_text(source_text)})


@needs_template
def test_machine_texts_and_translations_carry_to_the_same_file_and_message_when_unchanged():
    from services.phone import read_again
    with fresh_engine() as engine, engine.begin() as conn:
        case_id = make_case(conn)
        prev = _reading(conn, case_id)
        new = _reading(conn, case_id, state="captured", version="phone-capture-2", standing="pending", same_as=prev)
        same_old, same_new = _file_row(conn, prev, 10, "a" * 64), _file_row(conn, new, 10, "a" * 64)
        changed_old, _ = _file_row(conn, prev, 11, "b" * 64), _file_row(conn, new, 11, "c" * 64)
        t_same = _machine(conn, case_id, prev, same_old, "hola")
        _machine(conn, case_id, prev, changed_old, "otra")
        _translation(conn, case_id, prev, "derived_text", t_same, "hola")
        ev_old = _event(conn, case_id, prev, 1, "buenos dias")
        ev_new = _event(conn, case_id, new, 1, "buenos dias")
        moved_old = _event(conn, case_id, prev, 2, "adios")
        _event(conn, case_id, new, 2, "something else")
        _translation(conn, case_id, prev, "message", ev_old, "buenos dias")
        _translation(conn, case_id, prev, "message", moved_old, "adios")
        out = read_again.carry_machine_texts(conn, prev, new)
        assert out == {"machine_texts": 1, "machine_texts_left": 1, "translations": 2, "translations_left": 1}
        d = conn.execute(text("SELECT id, file_uid, text, model, created_at, parameters FROM phone_derived_texts "
                              "WHERE extraction_id = :e"), {"e": new}).one()
        assert (d.file_uid, d.text, d.model) == (same_new, "hola", "Whisper")
        assert d.parameters["carried_from"] == {"derived_text_id": str(t_same), "extraction_id": str(prev)}
        keys = dict(conn.execute(text("SELECT source_type, source_key FROM phone_translations WHERE extraction_id = "
                                      ":e"), {"e": new}).fetchall())
        assert keys == {"derived_text": d.id, "message": ev_new}
        # the earlier reading's rows are kept as they were
        assert conn.execute(text("SELECT count(*) FROM phone_derived_texts WHERE extraction_id = :e"),
                            {"e": prev}).scalar() == 2


@needs_template
def test_a_reading_never_interpreted_goes_before_readings_stale_only_from_a_rule_change():
    # 2 Dec 2026: a new mapping set made 30 phones stale (about 19 hours of passes); the two re-read phones captured
    # that night would have waited behind all of them, oldest capture first.
    from services.phone import sweep
    with fresh_engine() as engine, engine.begin() as conn:
        case_id = make_case(conn)
        old = _reading(conn, case_id, state="captured")
        conn.execute(text("INSERT INTO phone_interpretation_state (case_id, extraction_id, generation, status, "
                          "interpreter_version) VALUES (:c, :e, 1, 'done', 'an earlier interpreter')"),
                     {"c": case_id, "e": old})
        new = _reading(conn, case_id, state="captured", standing="pending")
        conn.execute(text("UPDATE phone_extractions SET captured_at = now() + interval '1 hour' WHERE id = :e"),
                     {"e": new})
        got = [x for x in sweep.candidates(conn, limit=None) if x in (old, new)]
        assert got == [new, old]
        assert sweep.candidates(conn, limit=1) == [new]


def test_the_sweep_retires_a_ready_re_read_after_each_phone_not_only_at_the_start_of_a_pass(monkeypatch):
    # 2 Dec 2026: both re-read phones were interpreted first, then waited for the pass to work through 30 stale phones.
    from services.phone import sweep
    calls = []

    class _Conn:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Engine:
        def connect(self):
            return _Conn()

    monkeypatch.setattr(sweep, "candidates", lambda conn, limit: ["a", "b"])
    monkeypatch.setattr(sweep, "interpret_one", lambda engine, ext: calls.append("interpret " + ext) or {})
    monkeypatch.setattr(sweep, "_retire_read_again", lambda engine: calls.append("retire"))
    sweep.run_pass(_Engine())
    assert calls == ["retire", "interpret a", "retire", "interpret b", "retire"]
