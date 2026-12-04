"""What a reading of a phone reads, counted the way the reading reads it (pd-phone, 4 Dec): the texts a reading
counts before it starts are the texts it reads (messages and e-mails with words and a time, then notes and calendar
entries), so it never reads "1,094 of 1,093"; and the messages it cannot read (no words, no time) are counted, so the
parts add up to the message count on the phone's facts.

Synthetic phone: every value is invented. Needs ``LOUPE_TEST_PHONE_PG_TEMPLATE_URL`` (tests/phone_pg.py)."""
from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import GEN, at, phone

OWNER, ANA = "phone:+12025550100", "phone:+12025550143"


def _msg(instant, body, kind="message"):
    return dict(kind=kind, instant=instant, body=body, thread="t",
                parties=[(ANA, "sender", False, None, "+12025550143"), (OWNER, "recipient", True, None, "+12025550100")])


def _calendar_entry(c, case, ext, ordinal, instant, title):
    uid = uuid.uuid4()
    base = {"c": case, "e": ext, "o": ordinal, "u": uid, "loc": "%s/0/r%d" % (ext, ordinal), "g": GEN}
    c.execute(text(
        "INSERT INTO phone_records (extraction_id, document_index, ordinal, parent_ordinal, top_ordinal, depth, model_type, "
        "source_model_id, deleted_state, is_partial, body) VALUES (:e, 0, :o, NULL, :o, 0, 'CalendarEntry', 'cal-1', NULL, "
        "false, CAST('[]' AS jsonb))"), base)
    c.execute(text(
        "INSERT INTO phone_record_summaries (case_id, extraction_id, document_index, ordinal, record_uid, "
        "root_record_uid, locator, model_type, generation, is_top_level, title, first_instant, has_time, has_point) "
        "VALUES (:c, :e, 0, :o, :u, :u, :loc, 'CalendarEntry', :g, true, 'synthetic', :i, true, false)"),
        dict(base, i=instant))
    c.execute(text(
        "INSERT INTO phone_texts (case_id, extraction_id, document_index, ordinal, record_uid, root_record_uid, locator, "
        "model_type, generation, text_uid, body_path, field_name, field_path, value_index, value, value_folded, "
        "effective_value) VALUES (:c, :e, 0, :o, :u, :u, :loc, 'CalendarEntry', :g, :tu, '0', 'Title', 'Title', 0, :v, "
        ":v, :v)"), dict(base, tu=uuid.uuid4(), v=title))


@needs_template
def test_a_reading_counts_the_texts_it_reads_and_the_messages_it_cannot():
    from services.mentions import messages as MS
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, owner=OWNER, events=[
                _msg(at(2024, 5, 1, 9), "Lunch at the synthetic diner Friday"),
                _msg(at(2024, 5, 1, 10), "See you there"),
                _msg(None, "a message with no time"),
                _msg(at(2024, 5, 1, 11), ""),
                _msg(at(2024, 5, 1, 12), "Your synthetic statement is ready", kind="email")])
            _calendar_entry(c, case, ext, 50, at(2024, 5, 3, 13), "Dentist, synthetic street")
        with Session(engine) as db:
            parts = MS.parts(db, case, ext)
            assert parts == {"messages": 2, "emails": 1, "notes": 0, "calendar": 1, "messages_unread": 2, "texts": 4}
            people = []
            read = len(MS.texts(db, case, ext, people, limit=100)) + len(MS.notes(db, case, ext, people))
            assert MS.count(db, case, ext) == read == 4  # the old count left the calendar entry out: 3 of 4 read
            facts_messages = db.execute(text(
                "SELECT count(*) FROM phone_comm_events WHERE extraction_id = :e AND kind = 'message'"), {"e": ext}).scalar()
            assert parts["messages"] + parts["messages_unread"] == facts_messages == 4
