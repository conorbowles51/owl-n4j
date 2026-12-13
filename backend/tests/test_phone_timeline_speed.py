"""The phones timeline on the largest case (cf-phonetime, 13 Dec 2026).

Measured on Phone reference 1 (14 phones, 411,586 messages and calls) at load 20-40, before these changes: the list's
index took 19-26 s on every visit (the count 10-16 s, the hidden device count 6-8 s) and a page of the busiest day
20-25 s, 9.3 s of it finding which other phones hold each message.

Fails on the code before: the index counted again on every call, the hidden count ran whatever the screen showed, and
the held-on query named no time span.
"""
from __future__ import annotations

from datetime import date

from services.phone import streams
from services.phone import timeline_lens as TL

CASE = "11111111-2222-3333-4444-555555555555"
P1, P2 = "aaaaaaaa-0000-0000-0000-000000000001", "aaaaaaaa-0000-0000-0000-000000000002"


def _f(**kw):
    return TL.TimelineLensFilter.model_validate({"case_id": CASE, **kw})


class _Rows(list):
    def fetchall(self):
        return list(self)


class _Conn:
    """Answers the count query with fixed rows and records every statement."""

    def __init__(self, rows=()):
        self.sql, self.params, self.rows = [], [], rows

    def execute(self, sql, params=None):
        self.sql.append(str(sql))
        self.params.append(params or {})
        if "count(*) AS n FROM u" in str(sql):
            return _Rows(self.rows)
        return _Rows()


def _quiet_index(monkeypatch, key):
    monkeypatch.setattr(TL, "_INDEX_CACHE", {})
    monkeypatch.setattr(TL, "snapshot", lambda conn, f, extra="": key[0] + extra)
    monkeypatch.setattr(streams, "resolve_zone", lambda conn, f: {"name": "UTC", "display_name": "UTC", "basis": "x",
                                                                  "mode": "case", "note": None})
    monkeypatch.setattr(streams, "envelope", lambda conn, f, **kw: {"case_id": CASE})
    monkeypatch.setattr(TL, "_union", lambda conn, f, zone: ("SELECT 1", {}))
    monkeypatch.setattr(TL, "_lane_labels", lambda conn, f, keys: {k: "Phone " + k[-1] for k in keys})


def test_the_index_counts_once_per_snapshot_and_again_when_the_phones_change(monkeypatch):
    key = ["s1"]
    _quiet_index(monkeypatch, key)
    from types import SimpleNamespace as R
    conn = _Conn([R(day=date(2024, 1, 5), lane=P1, src="comm", n=3), R(day=None, lane=P2, src="comm", n=2)])
    f = _f(lens_kinds=["messages", "calls"], count_hidden=False)
    a = TL.index(conn, f)
    counted = sum("count(*) AS n FROM u" in s for s in conn.sql)
    b = TL.index(conn, f)
    assert counted == 1 and sum("count(*) AS n FROM u" in s for s in conn.sql) == 1
    assert a["total"] == b["total"] == 5 and a["no_time_count"] == 2 and a["items"][0]["count"] == 3
    assert [x["count"] for x in b["lanes"]] == [3, 2]
    key[0] = "s2"  # a phone read again, renamed or retired: a new snapshot
    TL.index(conn, f)
    assert sum("count(*) AS n FROM u" in s for s in conn.sql) == 2


def test_the_kept_index_counts_are_bounded(monkeypatch):
    key = ["s"]
    _quiet_index(monkeypatch, key)
    conn = _Conn([])
    for i in range(TL._INDEX_CACHE_LIMIT + 5):
        key[0] = "s%d" % i
        TL.index(conn, _f(count_hidden=False))
    assert len(TL._INDEX_CACHE) == TL._INDEX_CACHE_LIMIT


def test_the_hidden_count_is_not_read_when_the_screen_does_not_show_it():
    conn = _Conn()
    assert TL.hidden_counts(conn, _f(lens_kinds=["messages"], count_hidden=False)) == {"count": 0, "by_kind": {},
                                                                                        "words": None}
    assert TL.hidden_counts(conn, _f(lens_kinds=["messages", "device", "sensor"])) == {"count": 0, "by_kind": {},
                                                                                        "words": None}
    assert conn.sql == []
    TL.hidden_counts(conn, _f(lens_kinds=["messages"]))  # the Timeline lens still counts them (T-7)
    assert len(conn.sql) == 1


def test_count_hidden_never_reaches_the_conversations_filter():
    sf = TL._stream_filter(_f(lens_kinds=["messages"], count_hidden=False))
    assert sf is not None and "count_hidden" not in sf.model_dump()


def test_the_other_phones_holding_a_page_are_looked_for_inside_the_pages_own_minutes(monkeypatch):
    from services.phone import readings
    monkeypatch.setattr(TL, "_scope_phones", lambda conn, f: [P1, P2])
    monkeypatch.setattr(readings, "phone_tags", lambda conn, case: {})
    monkeypatch.setattr(readings, "phone_labels", lambda conn, case: {})
    conn = _Conn()
    rows = [{"event_uid": "e1", "record_uid": "r1", "phone": {"extraction_id": P1}, "flags": [],
             "time": {"instant": "2024-01-05T11:40:37.250000Z"}},
            {"event_uid": "e2", "record_uid": "r2", "phone": {"extraction_id": P1}, "flags": [],
             "time": {"instant": "2024-01-05T13:02:59Z"}},
            {"event_uid": "e3", "record_uid": "r3", "phone": {"extraction_id": P1}, "flags": [], "time": {}}]
    monkeypatch.setattr(TL, "_scope_phones", lambda conn, f: [P1])  # one phone: no owner spans read
    TL.held_on(conn, _f(copies_across="once"), rows)
    held = [p for s, p in zip(conn.sql, conn.params) if "JOIN pv_comm_event o" in s]
    assert len(held) == 1
    assert held[0]["lo"].isoformat() == "2024-01-05T11:40:00+00:00"
    assert held[0]["hi"].isoformat() == "2024-01-05T13:03:00+00:00"
    assert all(r["held_on"][0]["record_uid"] == r["record_uid"] for r in rows)


def test_a_page_with_no_times_asks_nothing_about_other_phones(monkeypatch):
    from services.phone import readings
    monkeypatch.setattr(TL, "_scope_phones", lambda conn, f: [P1])
    monkeypatch.setattr(readings, "phone_tags", lambda conn, case: {})
    monkeypatch.setattr(readings, "phone_labels", lambda conn, case: {})
    conn = _Conn()
    rows = [{"event_uid": "e3", "record_uid": "r3", "phone": {"extraction_id": P1}, "flags": [], "time": {}}]
    TL.held_on(conn, _f(copies_across="once"), rows)
    assert not any("JOIN pv_comm_event o" in s for s in conn.sql) and len(rows[0]["held_on"]) == 1
