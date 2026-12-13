"""A phone's chronology, day by day (lx-phonechrono): kinds with navigation apart, days in the case time zone, who,
what and where per row, the case Timeline marks, Show on Timeline's locate, and adding and removing a phone record
on the case Timeline through the real resolver.

Invented data only: 555 numbers and made-up text. Needs the PostgreSQL phone template.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from services.phone import ids
from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import GEN, at, phone

pytestmark = needs_template
OWNER, ANA = "phone:+12025550100", "phone:+12025550143"


def _msg(instant, sender, recips, body="synthetic", kind="message", **kw):
    parties = [(sender, "sender" if kind == "message" else "caller", sender == OWNER, None, None)] + [
        (r, "recipient" if kind == "message" else "callee", r == OWNER, None, None) for r in recips]
    return dict(kind=kind, instant=instant, body=body, thread="t", parties=parties,
                direction="outgoing" if sender == OWNER else "incoming", **kw)


def _record(c, case, ext, ordinal, model_type, title, instant, point=None, timed=True, event=True, root=None):
    """``timed`` False: a record with no time at all. ``event`` False: its one time is not when something happened.
    ``root``: the record is a part of that top-level record."""
    rec = ids.record_uid(ext, 0, ordinal)
    base = {"c": case, "e": ext, "o": ordinal, "r": rec, "m": model_type, "g": GEN, "i": instant,
            "root": root or rec}
    c.execute(text(
        "INSERT INTO phone_record_summaries (case_id, extraction_id, document_index, ordinal, record_uid, "
        "root_record_uid, parent_record_uid, locator, model_type, generation, is_top_level, title, first_instant, "
        "has_time, has_point) VALUES (:c, :e, 0, :o, :r, :root, :par, 'x', :m, :g, :top, :t, :i, :ht, :hp)"),
        dict(base, t=title, hp=bool(point), ht=timed, top=root is None, par=root))
    if timed:
        c.execute(text(
            "INSERT INTO phone_time_values (case_id, extraction_id, document_index, ordinal, record_uid, "
            "root_record_uid, locator, model_type, generation, time_uid, body_path, field_name, field_path, "
            "value_index, instant, original_text, offset_state, offset_present, effective_instant, is_event_time) "
            "VALUES (:c, :e, 0, :o, :r, :root, 'x', :m, :g, :u, 'f', 'TimeStamp', 'TimeStamp', 0, :i, 'synthetic', "
            "'present', true, :i, :ev)"), dict(base, u=uuid.uuid4(), ev=event))
    # the record's Source field, as a report writes it: the app after the type in the title ("Location Apple Maps")
    src = title.split(" ", 1)[1] if " " in title else None
    if src:
        c.execute(text(
            "INSERT INTO phone_texts (case_id, extraction_id, document_index, ordinal, record_uid, root_record_uid, "
            "locator, model_type, generation, text_uid, body_path, field_name, field_path, value_index, value, "
            "value_folded, effective_value) VALUES (:c, :e, 0, :o, :r, :root, 'x', :m, :g, :u, 's', 'Source', 'Source', 0, "
            ":v, lower(:v), :v)"), dict(base, u=uuid.uuid4(), v=src))
    if point:
        c.execute(text(
            "INSERT INTO phone_location_points (case_id, extraction_id, document_index, ordinal, record_uid, "
            "root_record_uid, locator, model_type, generation, point_uid, coordinate_record_uid, lat, lon, accuracy_m, "
            "accuracy_basis, source_kind, instant) VALUES (:c, :e, 0, :o, :r, :r, 'x', :m, :g, :u, :r, :la, :lo, 25, "
            "'reported', 'test', :i)"), dict(base, u=uuid.uuid4(), la=point[0], lo=point[1]))
    return str(rec)


@pytest.fixture
def world():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            c.execute(text("INSERT INTO case_display_settings (case_id, time_zone, updated_by) VALUES (:c, 'America/New_York', (SELECT owner_user_id FROM cases WHERE id = :c))"),
                      {"c": case})
            ext, evs = phone(c, case, events=[
                # 14 Mar 2023 02:30 UTC is 13 Mar 22:30 in New York: a case-zone day, not a UTC one
                _msg(at(2023, 3, 14, 2, 30), ANA, [OWNER], body="late on the 13th"),
                _msg(at(2023, 3, 14, 13), OWNER, [ANA], body="on the 14th"),
                _msg(at(2023, 3, 14, 15), ANA, [OWNER], kind="call", call_duration_s=125, body=None),
            ])
            recs = {
                "maps": _record(c, case, ext, 100, "Location", "Location Apple Maps", at(2023, 3, 14, 14),
                                point=(38.9, -77.03)),
                "waze": _record(c, case, ext, 101, "SearchedItem", "SearchedItem Waze", at(2023, 3, 14, 14, 5)),
                "trip": _record(c, case, ext, 102, "Journey", "Journey Google Maps", at(2023, 3, 14, 14, 10)),
                "wifi": _record(c, case, ext, 103, "Location", "Location Home Wi-Fi", at(2023, 3, 14, 16),
                                point=(38.91, -77.04)),
                "web": _record(c, case, ext, 104, "SearchedItem", "SearchedItem Safari", at(2023, 3, 14, 17)),
                "dev": _record(c, case, ext, 105, "DeviceEvent", "DeviceEvent", at(2023, 3, 14, 18)),
            }
        yield {"engine": engine, "case": str(case), "ext": str(ext), "evs": evs, "recs": recs}


def test_navigation_is_its_own_kind_and_the_defaults_leave_web_and_device_out(world):
    from services.phone import chronology as CH
    with world["engine"].connect() as c:
        d = CH.days(c, world["case"], [world["ext"]])
    kinds = {k["key"]: k for k in d["kinds"]}
    # a Waze search, a journey and a maps app's place are navigation (cf-phoneapps: one navigation count on every
    # screen); a Wi-Fi place is a place; a Safari search is web
    assert kinds["navigation"]["count"] == 3 and kinds["locations"]["count"] == 1
    assert kinds["web"]["count"] == 1 and kinds["device"]["count"] == 1
    assert [k for k, v in kinds.items() if v["on"]] == ["messages", "calls", "navigation", "locations"]
    # every entry counted once: 3 communications + 6 others
    assert sum(v["count"] for v in kinds.values()) == 9


def test_days_are_the_case_time_zones_days(world):
    from services.phone import chronology as CH
    with world["engine"].connect() as c:
        d = CH.days(c, world["case"], [world["ext"]])
    assert d["zone"]["name"] == "America/New_York"
    by = {x["day"]: x for x in d["days"]}
    # the 02:30 UTC message is on the 13th in New York
    assert by["2023-03-13"]["by_kind"] == {"messages": 1}
    assert by["2023-03-14"]["by_kind"] == {"messages": 1, "calls": 1, "navigation": 3, "locations": 1}
    assert d["total"] == 7


def test_a_day_lists_who_what_and_where_in_time_order_and_equals_its_count(world):
    from services.phone import chronology as CH
    with world["engine"].connect() as c:
        days = {x["day"]: x["count"] for x in CH.days(c, world["case"], [world["ext"]])["days"]}
        d = CH.day(c, world["case"], [world["ext"]], "2023-03-14")
    assert d["total"] == days["2023-03-14"] == 6
    instants = [it["time"]["instant"] for it in d["items"]]
    assert instants == sorted(instants)
    assert [it["kind"] for it in d["items"]] == ["messages", "navigation", "navigation", "navigation", "calls",
                                                 "locations"]
    first = d["items"][0]
    assert first["what"] == "on the 14th" and first["who"] and "→" in first["who"]
    assert d["items"][4]["what"].startswith("Call")
    maps = next(it for it in d["items"] if it["record_uid"] == world["recs"]["maps"])
    assert maps["where"]["lat"] == pytest.approx(38.9) and "within 25 m" in maps["where"]["text"]
    assert len(d["places"]) == 2 and d["header"]
    # each row in words (pd-day B): the other side by direction, the place's source and position
    assert first["who_words"] and "to " in first["who_words"].lower() and first["what_words"] == "on the 14th"
    assert maps["who_words"] == "Location from Apple Maps" and maps["what_words"].startswith("Near 38.9")
    waze = next(it for it in d["items"] if it["record_uid"] == world["recs"]["waze"])
    assert waze["who_words"] == "Maps search in Waze"
    # a kind chosen by hand is added; navigation alone narrows to the three
    with world["engine"].connect() as c:
        assert CH.day(c, world["case"], [world["ext"]], "2023-03-14", ["navigation"])["total"] == 3
        assert CH.day(c, world["case"], [world["ext"]], "2023-03-14", ["web", "device"])["counts"] == {
            "web": 1, "device": 1}


def test_records_with_no_time_count_under_their_kind_and_are_listed_with_no_time(world):
    """pd-walk 4 Dec: the phone page said Web and searches 22 and Day said 19; three visited pages had no time, so no
    timeline entry, and Day neither counted nor listed them."""
    from services.phone import chronology as CH
    with world["engine"].begin() as c:
        ext, case = world["ext"], world["case"]
        page = _record(c, case, ext, 200, "VisitedPage", "VisitedPage Safari", None, timed=False)
        _record(c, case, ext, 201, "VisitedPage", "VisitedPage Chrome", None, timed=False)
        place = _record(c, case, ext, 202, "Location", "Location Home Wi-Fi", None, timed=False)
        # a time that is not when something happened (a last-modified time) is a time: never listed as none
        _record(c, case, ext, 203, "SearchedItem", "SearchedItem Safari", at(2023, 3, 15, 9), event=False)
        # a cookie is under Other records, as on the phone page
        _record(c, case, ext, 206, "Cookie", "Cookie example.test", None, timed=False)
        # a top-level record with no time of its own whose part has one is on Day once, through the part
        parent = _record(c, case, ext, 204, "VisitedPage", "VisitedPage Safari", None, timed=False)
        _record(c, case, ext, 205, "VisitedPage", "VisitedPage Safari", at(2023, 3, 15, 10), root=parent)
    with world["engine"].connect() as c:
        d = CH.days(c, world["case"], [world["ext"]])
        kinds = {k["key"]: k["count"] for k in d["kinds"]}
        assert kinds["web"] == 1 + 3 and kinds["locations"] == 1 + 1 and kinds["other"] == 1
        # the default kinds hold places: the place with no time is in Day's no-time line and the total
        assert d["no_time"] == 1 and d["total"] == 7 + 1
        none = CH.day(c, world["case"], [world["ext"]], None)
        assert none["total"] == 1 and none["items"][0]["record_uid"] == place
        assert none["items"][0]["time"]["instant"] is None and none["items"][0]["kind"] == "locations"
        web = CH.day(c, world["case"], [world["ext"]], None, ["web"])
        assert web["total"] == 2 and page in {it["record_uid"] for it in web["items"]}
        assert all(it["what"] and it["who_words"] is not None for it in web["items"])
        assert CH.days(c, world["case"], [world["ext"]], ["web"])["no_time"] == 2
        # a message's record is never counted again as a record with no time
        assert CH.days(c, world["case"], [world["ext"]], ["messages"])["no_time"] == 0


def test_unknown_kinds_are_refused(world):
    from services.phone import chronology as CH
    with world["engine"].connect() as c:
        with pytest.raises(ValueError):
            CH.days(c, world["case"], [world["ext"]], ["sms"])


def test_locate_gives_the_phone_and_case_zone_day(world):
    from services.phone import chronology as CH
    late = world["evs"][0]["record_uid"]
    with world["engine"].connect() as c:
        assert CH.locate(c, world["case"], str(late)) == {"extraction_id": world["ext"], "day": "2023-03-13",
                                                          "record_uid": str(late)}
        assert CH.locate(c, world["case"], world["recs"]["trip"])["day"] == "2023-03-14"
        with pytest.raises(LookupError):
            CH.locate(c, world["case"], str(uuid.uuid4()))


def test_a_real_phone_record_is_added_dated_marked_and_removed_in_one_step(world):
    """The phone build's resolver gives "first_instant", not "instant": before the fix every phone record was refused
    as undated, so none could reach the case Timeline."""
    from services.phone import chronology as CH
    from services.phone import resolvers
    from services.timeline_entries import TimelineAddition, list_entries, preview_addition, remove_entry, save_addition
    from postgres import link_types
    saved = dict(link_types._RESOLVERS)
    link_types.register_phone_resolver("phone_record", resolvers.resolve_record)
    try:
        with Session(world["engine"]) as db:
            msg = str(world["evs"][1]["record_uid"])
            req = TimelineAddition(source_kind="phone_record", source_ids=[msg, world["recs"]["trip"]])
            p = preview_addition(db, case_id=uuid.UUID(world["case"]), request=req)
            assert (p["ready"], p["undated"]) == (2, 0)
            ev = p["rows"][0]["event"]
            # the case zone's date and time; the phone and the message's own words
            assert (ev["date"], ev["time"]) == ("2023-03-14", "09:00")
            assert ev["source"]["extraction_id"] == world["ext"] and ev["source"]["phone_label"]
            assert "on the 14th" in ev["summary"]
            req.expected_revision = p["revision"]
            out = save_addition(db, case_id=uuid.UUID(world["case"]), request=req, actor="owner@example.test")
            assert out["added"] == 2
            with world["engine"].connect() as c:
                d = CH.day(c, world["case"], [world["ext"]], "2023-03-14")
            marked = {it["record_uid"]: it["on_case_timeline"] for it in d["items"] if it["on_case_timeline"]}
            assert set(marked) == {msg, world["recs"]["trip"]}
            assert len(list_entries(db, case_id=uuid.UUID(world["case"]))) == 2
            gone = remove_entry(db, case_id=uuid.UUID(world["case"]), event_key=marked[msg])
            assert gone["record_id"] == msg
            assert [e["source"]["id"] for e in list_entries(db, case_id=uuid.UUID(world["case"]))] == [
                world["recs"]["trip"]]
            with pytest.raises(LookupError):
                remove_entry(db, case_id=uuid.UUID(world["case"]), event_key=marked[msg])
            with pytest.raises(ValueError):
                remove_entry(db, case_id=uuid.UUID(world["case"]), event_key="neo4j-event-1")
    finally:
        link_types._RESOLVERS.clear()
        link_types._RESOLVERS.update(saved)


def test_the_records_with_no_time_have_their_own_index(world):
    """Finding a phone's records with no time reads this index, not every record summary of the case (7-8 s on the
    largest live phone without it)."""
    with world["engine"].connect() as c:
        d = c.execute(text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_phone_record_summaries_no_time'"))
        assert "NOT has_time" in d.scalar()


def test_the_index_is_built_again_while_an_old_read_is_open(world):
    """The 12:28 release on 4 Dec declined the concurrent build: a read had been open 13 h. The second revision
    builds it plainly then, which waits only for writers."""
    import importlib.util
    import os
    import time
    folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "postgres", "alembic", "versions")

    def load(name):
        spec = importlib.util.spec_from_file_location("_t_" + name[:-3], os.path.join(folder, name))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    again = load("20261204_phone_no_time_idx_again.py")
    first = load("20261204_phone_no_time_idx.py")
    engine = world["engine"]
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text("DROP INDEX ix_phone_record_summaries_no_time"))
    with engine.connect() as old:
        old.execute(text("SELECT count(*) FROM phone_record_summaries"))   # an open read, as pid 4039342 was
        time.sleep(1.2)
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            assert first._bounded().build(c, window=1, old_seconds=1, poll=0.2) == "skipped"
            assert again.build(c, old_seconds=1) == "built"
            assert again.build(c, old_seconds=1) == "kept"
            assert c.execute(text("SELECT i.indisvalid FROM pg_index i JOIN pg_class x ON x.oid = i.indexrelid WHERE "
                                  "x.relname = 'ix_phone_record_summaries_no_time'")).scalar() is True
