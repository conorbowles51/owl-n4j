"""The Phone summary and the conversation list read only the phone they show, and every number stays the one its list
gives (lx-phonespeed, 3 Dec 2026). On the walked case the summary took 52 to 166 s a phone and the list up to 18 s
(load 62 to 117): each summary statement compared the phone id as text, so no index served it and each read a whole
table; it asked for the count of each app, week and the deleted separately; it read the owner of every phone of the
case three times; and the list's "unreadable" check read each message's parts from the table. Synthetic data only."""
from __future__ import annotations

import re

import pytest
from sqlalchemy import event, text

from services.phone import profile, streams
from services.phone.filters import StreamFilter
from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import at, phone

pytestmark = needs_template
OWNER = "phone:+12025550100"
BIG_TABLES = ("phone_comm_events", "phone_record_summaries", "phone_files", "phone_time_values", "phone_records",
              "phone_participations", "phone_texts", "phone_location_points")


def person(i):
    return "phone:+120255502%02d" % i


def msg(instant, who, app="WhatsApp", **kw):
    return dict(kind="message", instant=instant, body="hello", direction="incoming", thread="t%s" % who[-2:], app=app,
                parties=[(who, "sender", False, None, None), (OWNER, "recipient", True, None, None)], **kw)


@pytest.fixture(scope="module")
def world():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            events = []
            # twelve people, person i writing i + 1 times over three weeks (ties at the edge of the ten shown)
            for i in range(12):
                for j in range(min(i, 9) + 1):
                    events.append(msg(at(2023, 3, 1 + (i + j) % 20, 10 + j % 8), person(i)))
            # an SMS and its app copy (one copy group), a deleted copy, the trash, an undated message and a call
            events += [msg(at(2023, 3, 6, 9), person(1), app=None, dup="d1"),
                       msg(at(2023, 3, 6, 9), person(1), dup="d1", deleted_state="Deleted"),
                       msg(at(2023, 3, 7, 9), person(2), deleted_state="Trash"),
                       msg(None, person(3), app="Telegram"),
                       dict(kind="call", instant=at(2023, 3, 8, 9), direction="outgoing", app=None,
                            parties=[(OWNER, "sender", True, None, None), (person(4), "recipient", False, None, None)])]
            ext, _ = phone(c, case, device_zone="America/New_York", events=events)
            others = [phone(c, case, label="C%d" % n, events=[msg(at(2023, 4, n), person(n))])[0] for n in (5, 6)]
        yield {"engine": engine, "case": str(case), "ext": str(ext), "phones": [str(ext)] + [str(o) for o in others]}


def listed(c, w, **kw):
    return streams.shown_count(c, StreamFilter.model_validate({"case_id": w["case"], "phones": [w["ext"]], **kw}))


def test_every_summary_count_is_the_count_of_the_list_it_opens(world):
    with world["engine"].connect() as c:
        p = profile.profile(c, world["case"], world["ext"])
        assert {a["app"]: a["events"] for a in p["apps"]} == {
            a: listed(c, world, apps=[a]) for a in ("WhatsApp", None, "Telegram")}
        assert p["deleted"]["comm_events"] == listed(c, world, deleted_states=["Deleted", "Trash"]) == 2
        assert p["busiest_weeks"]
        for wk in p["busiest_weeks"]:  # the days of the week in the summary's zone, as its link opens them
            start, end = _week_bounds(wk, p["zone_name"])
            n = streams.shown_count(c, StreamFilter.model_validate({
                "case_id": world["case"], "phones": [world["ext"]], "include_no_time": False,
                "from_instant": start, "to_instant": end}))
            assert wk["events"] == n
        # the ten people shown are the first ten of the whole labelled list, owner left out
        everyone = streams.participant_list(c, StreamFilter.model_validate({"case_id": world["case"],
                                                                            "phones": [world["ext"]]}))
        top = [x for x in everyone["items"] if not x["label"].get("is_owner")][:profile.TOP_PEOPLE]
        assert [(t["text"], t["events"]) for t in p["top_people"]] == [
            (profile.L.label_text(x["label"]), x["events"]) for x in top]
        # the phone's own counts are the phone list's
        from services.phone import records
        assert p["phone"]["counts"] == next(x for x in records.phones(c, world["case"])
                                            if x["extraction_id"] == world["ext"])["counts"]


def _week_bounds(wk, zone):
    from datetime import date, timedelta
    from services.phone import time_display as T
    first, last = date.fromisoformat(wk["week"]), date.fromisoformat(wk["last_day"])
    return (T.day_bounds(first, zone)[0].isoformat(),
            (T.day_bounds(last, zone)[1] - timedelta(milliseconds=1)).isoformat())


def test_the_summary_reads_each_phones_owner_once(world):
    """Old code: a label context per part of the summary, each reading the owner of every phone of the case."""
    seen = []

    def count(conn, cursor, statement, *a):
        seen.append(statement)
    event.listen(world["engine"], "before_cursor_execute", count)
    try:
        with world["engine"].connect() as c:
            profile.profile(c, world["case"], world["ext"])
    finally:
        event.remove(world["engine"], "before_cursor_execute", count)
    owner_reads = [s for s in seen if "FROM pv_owner_candidate WHERE extraction_id" in s]
    assert len(owner_reads) == len(world["phones"]) + 1  # every phone once for names, the shown phone for its owner


def _statements(engine, fn):
    seen = []

    def keep(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("SELECT", "WITH")):
            seen.append((statement, parameters))
    event.listen(engine, "before_cursor_execute", keep)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", keep)
    return seen


def _unbounded(plan):
    """The scans of a large phone table that no index condition bounds: a sequential scan, or an index read end to
    end with the condition only as a filter."""
    out = []
    if plan.get("Relation Name") in BIG_TABLES and not (plan.get("Index Cond") or plan.get("Recheck Cond")):
        out.append("%s on %s" % (plan["Node Type"], plan["Relation Name"]))
    for child in plan.get("Plans", ()):
        out += _unbounded(child)
    return out


def test_no_summary_statement_reads_a_whole_phone_table(world):
    """Every read of a large phone table is bounded by an index condition. A phone id compared as text
    (``extraction_id::text = :e``) matches no index, so with sequential reads priced out the planner reads a whole
    index instead and filters it."""
    eng = world["engine"]
    with eng.connect() as c:
        stmts = _statements(eng, lambda: profile.profile(c, world["case"], world["ext"]))
        c.execute(text("SET enable_seqscan = off"))
        whole = []
        for sql, params in stmts:
            plan = c.exec_driver_sql("EXPLAIN (FORMAT JSON) " + sql, params).scalar()[0]["Plan"]
            whole += [(u, sql[:120]) for u in _unbounded(plan)]
        assert whole == []


def test_the_list_finds_unreadable_messages_from_their_own_index(world):
    eng = world["engine"]
    f = StreamFilter.model_validate({"case_id": world["case"], "phones": [world["ext"]]})
    with eng.connect() as c:
        stmts = _statements(eng, lambda: streams.thread_list(c, f))
        main = [(s, p) for s, p in stmts if "ScrambledMessageData" in s]
        assert len(main) == 1
        c.execute(text("SET enable_seqscan = off"))
        plan = "\n".join(r[0] for r in c.exec_driver_sql("EXPLAIN " + main[0][0], main[0][1]))
        assert "ix_phone_record_summaries_unreadable" in plan


def test_shown_counts_refuses_a_filter_that_already_chooses_what_it_adds(world):
    with world["engine"].connect() as c:
        with pytest.raises(ValueError):
            streams.shown_counts(c, StreamFilter.model_validate({"case_id": world["case"], "apps": ["WhatsApp"]}))
