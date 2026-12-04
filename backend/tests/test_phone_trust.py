"""Is the phone complete? and Check a record yourself (pd-trust A to C). Synthetic data only.

- the completeness facts answer first: complete, not complete with the missing count, or partly read with what is
  missing and what it means, never a missing count for a partly read report;
- the "Why, and what to do" cell is empty for a category that matches;
- a partly read phone read by the current reader says why reading it again would not help;
- a record is found by its id, by its entry number in a Reader category, or by its words, and when it is not here
  the answer says why (after the stop on a partly read phone).
"""
from __future__ import annotations

import json

from sqlalchemy import text

from services.phone import facts, read_again, record_check
from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import at, phone

pytestmark = needs_template
OWNER = "phone:+12025550100"


def msg(instant, who, body="hello"):
    return dict(kind="message", instant=instant, body=body, direction="incoming", thread=None, app="WhatsApp",
                parties=[(who, "sender", False, None, None), (OWNER, "recipient", True, None, None)])


def _counts(c, ext, report: dict):
    """The report's own counts (the counter's paths), as phone_extraction_documents holds them."""
    paths = {"project/decodedData/modelType[%s]/model[%s]" % (t, t): {"elements": n} for t, n in report.items()}
    c.execute(text("UPDATE phone_extraction_documents SET source_counts = CAST(:s AS jsonb) WHERE extraction_id = :e"),
              {"e": ext, "s": json.dumps({"paths": paths})})


def _partly(c, ext, line=632):
    c.execute(text("UPDATE phone_extractions SET capture_code_version = :v, flags = CAST(:f AS jsonb) WHERE id = :e"),
              {"e": ext, "v": read_again.CURRENT_READER, "f": json.dumps(
                  {"incomplete_source": {"line": line, "open_path":
                                         "project/decodedData/modelType[Password]/model[Password]/field"}})})


def test_complete_phone_answers_complete_and_leaves_matching_rows_without_a_reason():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2023, 5, 1), "phone:+12025550201")])
            _counts(c, ext, {"InstantMessage": 1})
        with engine.connect() as c:
            d = facts.completeness(c, str(case), str(ext))
    assert d["answer"]["state"] == "complete" and d["answer"]["headline"].startswith("Complete.")
    row = next(r for r in d["rows"] if r["model_type"] == "InstantMessage")
    assert row["state"] == "same" and row["why"] is None
    assert d["again"] is None
    assert "Cellebrite Reader" in d["counted_words"]


def test_a_phone_with_fewer_records_says_how_many_are_missing():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2023, 5, 1), "phone:+12025550201")])
            _counts(c, ext, {"InstantMessage": 4})
        with engine.connect() as c:
            d = facts.completeness(c, str(case), str(ext))
    a = d["answer"]
    assert a["state"] == "differs"
    assert "3 of the report's 4 records are not in Loupe" in a["headline"]
    assert not a["headline"].startswith("Complete")
    row = next(r for r in d["rows"] if r["model_type"] == "InstantMessage")
    assert row["state"] == "fewer" and "3 fewer" in row["why"]


def test_partly_read_phone_answers_partly_read_without_a_missing_count_and_says_why_not_again():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2024, 6, 15), "phone:+12025550201")],
                           capture_state="captured_incomplete",
                           metadata={"DeviceInfoExtractionStartDateTime": "06/15/2024 09:30:00 AM +00:00"})
            _partly(c, ext)
        with engine.connect() as c:
            d = facts.completeness(c, str(case), str(ext))
    a = d["answer"]
    assert a["state"] == "partly" and a["headline"].startswith("Partly read.")
    assert "not known until it is read again" in a["detail"]
    assert a["means"] and "does not mean nothing happened" in a["means"]
    # the last day read is the extraction day: said once, not as "from then until then"
    assert "the day the phone was extracted" in d["stop"]["missing_words"]
    assert d["again"]["can"] is False and "stop at the same place" in d["again"]["words"]
    assert all(r["state_words"] != "Same" for r in d["rows"])


def _records(c, ext, rows):
    """phone_records of one type with ids: (ordinal, model_type, source id, body text)."""
    for o, mt, sid, txt in rows:
        body = ["model", {"type": mt}, None,
                [["field", {"name": "Data" if mt == "Password" else "Name"}, None, [["value", {"type": "String"}, txt, []]]]]]
        c.execute(text(
            "INSERT INTO phone_records (extraction_id, document_index, ordinal, parent_ordinal, top_ordinal, depth, "
            "model_type, source_model_id, deleted_state, is_partial, body) VALUES (:e, 0, :o, NULL, :o, 0, :t, :s, "
            "'Intact', false, CAST(:b AS jsonb))"), {"e": ext, "o": o, "t": mt, "s": sid, "b": json.dumps(body)})


SID = "662c2b19-39a2-308d-6db6-e08bde15db46"


def _world(engine, partly=False):
    with engine.begin() as c:
        case = make_case(c)
        ext, _ = phone(c, case, events=[msg(at(2024, 2, 18, 19), "phone:+12025550201", "Te veo en el taller a las 8")],
                       capture_state="captured_incomplete" if partly else "captured")
        if partly:
            _partly(c, ext)
        _records(c, ext, [(500, "Contact", None, "Rafa"), (501, "Contact", None, "Dorian"),
                          (502, "Password", SID, "hunter2")])
    return str(case), str(ext)


def test_a_record_is_found_by_its_id_and_a_password_comes_back_masked():
    with fresh_engine() as engine:
        case, ext = _world(engine)
        with engine.connect() as c:
            r = record_check.check(c, case, ext, SID.upper())
    assert r["how"] == "id" and len(r["found"]) == 1
    f = r["found"][0]
    assert f["model_type"] == "Password" and f["entry"] == 1 and f["link"].endswith(f["record_uid"])
    assert all("hunter2" not in x["text"] for x in f["fields"])


def test_an_entry_number_finds_that_entry_of_each_category_or_of_the_chosen_one():
    with fresh_engine() as engine:
        case, ext = _world(engine)
        with engine.connect() as c:
            two = record_check.check(c, case, ext, "#2")
            one = record_check.check(c, case, ext, "1", model_type="Contact")
            far = record_check.check(c, case, ext, "40", model_type="Contact")
    assert [(f["category"], f["entry"]) for f in two["found"]] == [("Contacts", 2)]
    assert [x["text"] for x in two["found"][0]["fields"]] == ["Dorian"]
    assert one["found"][0]["fields"][0]["text"] == "Rafa"
    assert far["found"] == [] and "Loupe holds 2 Contacts entries" in far["why"]


def test_words_are_found_on_this_phone_and_missing_words_say_why():
    with fresh_engine() as engine:
        case, ext = _world(engine)
        with engine.connect() as c:
            hit = record_check.check(c, case, ext, "taller a las 8")
            miss = record_check.check(c, case, ext, "nunca dicho aqui")
    assert hit["how"] == "words" and hit["total"] >= 1 and hit["hits"]
    assert miss["total"] == 0 and miss["why"].startswith("Not in Loupe")


def test_on_a_partly_read_phone_a_missing_record_may_come_after_the_stop():
    with fresh_engine() as engine:
        case, ext = _world(engine, partly=True)
        with engine.connect() as c:
            r = record_check.check(c, case, ext, "1a2b3c4d-0000-0000-0000-000000000000")
            n = record_check.check(c, case, ext, "12906")
    assert r["found"] == [] and "read only part way" in r["why"] and "line 632" in r["why"]
    assert n["found"] == [] and "read only part way" in n["why"]


def test_a_found_record_shows_its_time_once_in_the_case_zone_never_as_the_report_writes_it():
    with fresh_engine() as engine:
        case, ext = _world(engine)
        with engine.begin() as c:
            body = ["model", {"type": "Call"}, None,
                    [["field", {"name": "TimeStamp"}, None, [["value", {"type": "TimeStamp"}, "2024-01-01T18:24:50.390+00:00", []]]],
                     ["field", {"name": "Direction"}, None, [["value", {"type": "String"}, "Incoming", []]]]]]
            c.execute(text(
                "INSERT INTO phone_records (extraction_id, document_index, ordinal, parent_ordinal, top_ordinal, depth, "
                "model_type, deleted_state, is_partial, body) VALUES (:e, 0, 600, NULL, 600, 0, 'Call', 'Intact', false, "
                "CAST(:b AS jsonb))"), {"e": ext, "b": json.dumps(body)})
        with engine.connect() as c:
            r = record_check.check(c, case, ext, "1", model_type="Call")
    assert [f["name"] for f in r["found"][0]["fields"]] == ["Direction"]
