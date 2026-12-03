"""One source of facts about each phone (pd-facts): every count is the length of the list it opens, the parts of each
count add up to it, a chat's messages count under the chat's app (UXP-02), and the shape, people, completeness and
owner sections read the same lists. Synthetic data only."""
from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from services.phone import comms, facts, media, streams, type_lists
from services.phone.filters import StreamFilter
from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import GEN, at, phone

pytestmark = needs_template
OWNER = "phone:+12025550100"


def person(i):
    return "phone:+120255502%02d" % i


def msg(instant, who, app="WhatsApp", thread=None, **kw):
    return dict(kind="message", instant=instant, body="hello", direction="incoming", thread=thread, app=app,
                parties=[(who, "sender", False, None, None), (OWNER, "recipient", True, None, None)], **kw)


def call(instant, who, status):
    return dict(kind="call", instant=instant, direction="incoming", app=None, call_status=status,
                parties=[(who, "sender", False, None, None), (OWNER, "recipient", True, None, None)])


def _records(c, case, ext, rows):
    """Top-level records of other types: (model_type, deleted_state, instant)."""
    for i, (mt, ds, inst) in enumerate(rows):
        uid = uuid.uuid4()
        c.execute(text(
            "INSERT INTO phone_record_summaries (case_id, extraction_id, document_index, ordinal, record_uid, "
            "root_record_uid, locator, model_type, generation, is_top_level, title, first_instant, has_time, has_point, "
            "deleted_state) VALUES (:c, :e, 0, :o, :u, :u, :loc, :mt, :g, true, 'synthetic', :i, :ht, false, :ds)"),
            {"c": case, "e": ext, "o": 5000 + i, "u": uid, "loc": "%s/0/r%d" % (ext, 5000 + i), "mt": mt, "g": GEN,
             "i": inst, "ht": inst is not None, "ds": ds})


def _files(c, ext, rows):
    """Files: (category, deleted_state)."""
    for i, (cat, ds) in enumerate(rows):
        c.execute(text(
            "INSERT INTO phone_files (extraction_id, document_index, ordinal, file_uid, local_path, outcome, tags, "
            "body) VALUES (:e, 0, :o, :f, 'synthetic/x', 'no_hash', :t, CAST(:b AS jsonb))"),
            {"e": ext, "o": 9000 + i, "f": uuid.uuid4(), "t": cat,
             "b": json.dumps(["file", {"deleted": ds} if ds else {}])})


@pytest.fixture(scope="module")
def world():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            events = []
            # a WhatsApp chat whose messages name no app themselves: the chat names it (UXP-02)
            for j in range(6):
                events.append(msg(at(2023, 3, 1, 9 + j), person(1), app=None, thread="wa"))
            for j in range(3):
                events.append(msg(at(2023, 3, 2, 9 + j), person(2), app="Telegram", thread="tg"))
            # an SMS and its iMessage copy (one copy group), and two more plain SMS
            events += [msg(at(2023, 3, 3, 9), person(3), app=None, dup="d1"),
                       msg(at(2023, 3, 3, 9), person(3), app="iMessage: someone@icloud.com", dup="d1"),
                       msg(at(2023, 3, 3, 10), person(3), app=None),
                       msg(at(2023, 3, 10, 10), person(3), app=None, deleted_state="Deleted"),
                       msg(None, person(4), app="Telegram")]
            events += [call(at(2023, 3, 1, 20), person(1), "Established"),
                       call(at(2023, 3, 1, 21), person(1), "Missed"),
                       call(at(2023, 3, 2, 20), person(2), "Rejected"),
                       call(at(2023, 3, 3, 20), person(2), None),
                       call(at(2023, 3, 3, 21), person(2), ""),
                       call(at(2023, 3, 10, 20), person(2), "SomethingNew")]
            ext, _ = phone(c, case, device_zone="America/New_York", events=events,
                           threads={"wa": {"app": "WhatsApp"}})
            _records(c, case, ext, [("Contact", "Intact", None), ("Contact", "Deleted", None),
                                    ("Location", "Intact", at(2023, 3, 1)), ("Journey", "Intact", at(2023, 3, 1)),
                                    ("VisitedPage", "Trash", at(2023, 3, 2)), ("Note", "Intact", None)])
            _files(c, ext, [("Image", None), ("Image", "Deleted"), ("Video", None), ("Audio", None),
                            ("Document", None)])
            other, _ = phone(c, case, label="C9", events=[msg(at(2023, 4, 1), person(5))],
                             contacts={OWNER: "Priya"})
            inherited = comms.inherit_chat_app_all(c)
        yield {"engine": engine, "case": str(case), "ext": str(ext), "other": str(other), "inherited": inherited}


def _f(w, **kw):
    return StreamFilter.model_validate(dict({"case_id": w["case"], "phones": [w["ext"]]}, **kw))


def _stream_rows(c, f) -> int:
    """The rows the Conversations list shows under ``f``, read day by day as the screen reads them."""
    idx = streams.index_comm_events(c, f)
    days = [i["day"] for i in idx["items"]] + ([None] if idx["no_time_count"] else [])
    n = 0
    for d in days:
        off = 0
        while True:
            got = streams.window_comm_events(c, f, snapshot_token=idx["snapshot"], day=d, offset=off,
                                             limit=streams.WINDOW_MAX)["items"]
            n += len(got)
            if len(got) < streams.WINDOW_MAX:
                break
            off += len(got)
    return n


def _list_rows(c, w, lst) -> int:
    if lst["screen"] == "conversations":
        return _stream_rows(c, StreamFilter.model_validate(dict(lst["filter"], case_id=w["case"])))
    if lst["screen"] == "records":
        n, cur = 0, None
        while True:
            pg = type_lists.page(c, w["case"], lst["model_type"], extraction_ids=[w["ext"]],
                                 placement=lst["placement"], deleted=lst["deleted"], cursor=cur, limit=500)
            n += len(pg["items"])
            cur = pg["next"]
            if not cur:
                return n
    if lst["screen"] == "media":
        got = media.window(c, w["case"], lst["filter"], 0, 200)["items"]
        assert media.index(c, w["case"], lst["filter"])["total"] == len(got)
        return len(got)
    raise AssertionError(lst)


def test_a_chat_message_takes_its_chat_app_with_the_flag(world):
    assert world["inherited"] == {world["ext"]: 6}
    with world["engine"].connect() as c:
        rows = c.execute(text("SELECT app, flags FROM phone_comm_events WHERE extraction_id = :e AND thread_key LIKE "
                              "'chat:%wa'"), {"e": world["ext"]}).fetchall()
        assert rows and all(r.app == "WhatsApp" and comms.APP_FROM_CHAT in r.flags for r in rows)
        # idempotent: a second run changes nothing
        assert comms.inherit_chat_app_all(c) == {}


def test_every_count_is_the_length_of_the_list_it_opens(world):
    with world["engine"].connect() as c:
        out = facts.counts(c, world["case"], world["ext"])
        checked = 0
        for t in out["tiles"]:
            if t["list"]:
                assert t["count"] == _list_rows(c, world, t["list"]), t["key"]
                checked += 1
            for p in t["parts"]:
                assert p["count"] == _list_rows(c, world, p["list"]), p["key"]
                checked += 1
        assert checked >= 20


def test_the_parts_of_each_count_add_up_to_it(world):
    with world["engine"].connect() as c:
        tiles = {t["key"]: t for t in facts.counts(c, world["case"], world["ext"])["tiles"]}
    for t in tiles.values():
        if t["parts"]:
            assert sum(p["count"] for p in t["parts"]) - t["overlap"] == t["count"], t["key"]
            assert t["overlap"] >= 0
    m = tiles["messages"]
    assert m["count"] == 13  # 6 WhatsApp + 4 Telegram + the SMS group counted once + 2 SMS
    assert {p["label"]: p["count"] for p in m["parts"]} == {
        "WhatsApp": 6, "Telegram": 4, "No app named in the report": 3, "iMessage": 1}
    assert m["overlap"] == 1 and "two apps" in m["overlap_words"]
    assert {p["label"]: p["count"] for p in tiles["calls"]["parts"]} == {
        "Answered": 1, "Missed": 1, "Declined": 1, "Outcome not recorded": 2, "SomethingNew": 1}
    assert {p["key"]: p["count"] for p in tiles["deleted"]["parts"]} == {
        "deleted:message": 1, "deleted:file:Image": 1, "deleted:type:Contact": 1, "deleted:type:VisitedPage": 1}
    assert tiles["deleted"]["count"] == 4
    assert tiles["pictures_video"]["count"] == 3 and tiles["audio"]["count"] == 1
    assert tiles["places"]["count"] == 2 and tiles["notes"]["count"] == 2
    assert tiles["contacts"]["count"] == 2


def test_a_blank_call_outcome_is_not_recorded_in_the_list_too(world):
    with world["engine"].connect() as c:
        assert streams.shown_count(c, _f(world, kinds=["call"], call_statuses=[None])) == 2
        assert streams.shown_count(c, _f(world, kinds=["call"], call_statuses=["Missed", None])) == 3


def test_shape_days_weeks_busiest_and_gaps(world):
    with world["engine"].connect() as c:
        s = facts.shape(c, world["case"], world["ext"])
    days = {d["day"]: d["count"] for d in s["days"]}
    assert sum(days.values()) + s["no_time"] == s["total"]
    assert sum(w["count"] for w in s["weeks"]) == sum(days.values())
    assert s["busiest_days"][0]["count"] == max(days.values())
    assert [b["count"] for b in s["busiest_days"]] == sorted((b["count"] for b in s["busiest_days"]), reverse=True)
    # nothing between 3 (or 4, by the case zone) and 10 March: one gap, linked to the days around it
    assert len(s["gaps"]) == 1
    g = s["gaps"][0]
    first, last = date.fromisoformat(g["first_day"]), date.fromisoformat(g["last_day"])
    assert (last - first).days + 1 == g["days"] >= facts.GAP_MIN_DAYS
    assert g["before"]["day"] == (first - timedelta(days=1)).isoformat() and "/day?day=" in g["after"]["link"]


def test_top_people_leave_the_owner_out_and_their_counts_open_their_lists(world):
    with world["engine"].connect() as c:
        p = facts.people(c, world["case"], world["ext"])
        assert p["items"] and all(i["identity_key"] != OWNER for i in p["items"])
        for i in p["items"]:
            assert i["messages"] == streams.shown_count(c, _f(world, kinds=["message"], participants=[i["identity_key"]]))
            assert i["calls"] == streams.shown_count(c, _f(world, kinds=["call"], participants=[i["identity_key"]]))
        assert [i["events"] for i in p["items"]] == sorted((i["events"] for i in p["items"]), reverse=True)


def test_owner_clues_name_their_source_and_the_name_other_phones_save(world):
    with world["engine"].connect() as c:
        o = facts.owner(c, world["case"], world["ext"])
    saved = [x for x in o["clues"] if x["kind"] == "saved_elsewhere"]
    assert [(x["value"], x["source"]) for x in saved] == [("Priya", "Other phones in this case")]
    assert all(x["source"] for x in o["clues"])
    assert o["confirmed"] is None


def test_partly_read_report_says_where_reading_stopped():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2023, 5, 1), person(1)), msg(at(2023, 5, 7), person(2))],
                           capture_state="captured_incomplete")
            c.execute(text("UPDATE phone_extractions SET flags = CAST(:f AS jsonb) WHERE id = :e"), {"e": ext, "f": json.dumps(
                {"incomplete_source": {"line": 9812, "column": 4, "document": "r.xml",
                                       "open_path": "project/decodedData/modelType[Password]/model[Password]/field"}})})
            for i in range(41):  # 41 saved-password records kept before the fault
                c.execute(text(
                    "INSERT INTO phone_records (extraction_id, document_index, ordinal, parent_ordinal, top_ordinal, "
                    "depth, model_type, deleted_state, is_partial, body) VALUES (:e, 0, :o, NULL, :o, 0, 'Password', "
                    "'Intact', false, CAST('[]' AS jsonb))"), {"e": ext, "o": 100 + i})
        with engine.connect() as c:
            d = facts.completeness(c, str(case), str(ext))
    assert d["whole"] is False
    st = d["stop"]
    assert st["line"] == 9812 and st["record_type"] == "Password" and st["entry"] == 42
    assert "entry 42 of its Password records" in st["words"] and "line 9,812" in st["words"]
    assert st["last_read_day"] and "not known until it is read again" in st["missing_words"]


def test_the_entry_reading_stopped_in_is_kept_in_part():
    """When the cut entry was read in part it is kept (is_partial) and is the entry named, not the one after it
    (live check of 3 Dec: the cut report's one Password record was named entry 2)."""
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2023, 5, 1), person(1))], capture_state="captured_incomplete",
                           metadata={"DeviceInfoExtractionStartDateTime": "06/15/2024 09:30:00 AM +00:00"})
            c.execute(text("UPDATE phone_extractions SET flags = CAST(:f AS jsonb) WHERE id = :e"), {"e": ext, "f": json.dumps(
                {"incomplete_source": {"line": 632, "open_path": "project/decodedData/modelType[Password]/model[Password]"}})})
            c.execute(text(
                "INSERT INTO phone_records (extraction_id, document_index, ordinal, parent_ordinal, top_ordinal, depth, "
                "model_type, deleted_state, is_partial, body) VALUES (:e, 0, 100, NULL, 100, 0, 'Password', 'Intact', "
                "true, CAST('[]' AS jsonb))"), {"e": ext})
        with engine.connect() as c:
            st = facts.completeness(c, str(case), str(ext))["stop"]
    assert st["entry"] == 1 and st["entry_kept_in_part"] and "entry 1 of" in st["words"]
    assert st["extracted"] and "2024" in st["extracted"] and "+00:00" not in st["missing_words"]


def test_unknown_phone_is_not_found(world):
    with world["engine"].connect() as c:
        with pytest.raises(facts.NotFound):
            facts.counts(c, world["case"], str(uuid.uuid4()))


def test_an_app_link_carries_the_app_name_escaped_once(world):
    """The live "Native Messages" part linked apps=Native%2520Messages: the list read "Native%20Messages" and
    matched nothing. Each part's link must name exactly the apps its list filters on."""
    from urllib.parse import parse_qs, urlparse
    with world["engine"].connect() as c:
        tiles = {t["key"]: t for t in facts.counts(c, world["case"], world["ext"])["tiles"]}
    apps = [p for p in tiles["messages"]["parts"] if p["list"]["filter"].get("apps")]
    assert any(" " in a for p in apps for a in p["list"]["filter"]["apps"] if a)
    for p in apps:
        linked = parse_qs(urlparse(p["link"]).query)["apps"][0].split(",")
        assert linked == ["not-recorded" if a is None else a for a in p["list"]["filter"]["apps"]]


def test_other_phones_it_is_in_touch_with_count_its_lists_and_skip_its_own_owner():
    """Next for this phone (pd-phone C): the case's other phones whose owner this phone talks to, by messages."""
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2023, 3, 1, 9 + j), person(1)) for j in range(3)]
                           + [call(at(2023, 3, 2, 9), person(1), "Established"), msg(at(2023, 3, 3, 9), person(2))])
            b, _ = phone(c, case, label="B", owner=person(1), events=[msg(at(2023, 4, 1), person(3))])
            phone(c, case, label="Same owner", events=[msg(at(2023, 4, 2), person(3))])
            phone(c, case, label="Stranger", owner=person(9), events=[msg(at(2023, 4, 3), person(3))])
        with engine.connect() as c:
            got = facts.people(c, str(case), str(ext))["phones"]
            assert [(g["extraction_id"], g["messages"], g["calls"]) for g in got] == [(str(b), 3, 1)]
            f = StreamFilter.model_validate(dict(got[0]["list"]["filter"], case_id=str(case)))
            assert got[0]["messages"] == streams.shown_count(c, f) == _stream_rows(c, f)
            assert "people=phone:%2B" in got[0]["messages_link"]
