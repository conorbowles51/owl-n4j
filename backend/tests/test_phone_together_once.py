"""Several phones together (pd-multi): a message held on two phones is one row, tagged with both, and where the phones
disagree is said on the row.

Invented data only: 555 numbers and made-up text. Needs the PostgreSQL phone template.
"""
from __future__ import annotations

import pytest

from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import at, phone
from tests.test_phone_home_facets import _call, _m

pytestmark = needs_template
OWNER1, OWNER2, OWNER3, ANA = ("phone:+12025550100", "phone:+12025550101", "phone:+12025550102",
                               "phone:+12025550143")


@pytest.fixture
def world():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            p1, _ = phone(c, case, label="P1", owner=OWNER1, events=[
                _m(at(2024, 1, 5, 11, 40), OWNER2, [OWNER1], "Sent you the invoice", OWNER1),     # also on P2
                _m(at(2024, 1, 6, 9, 14), OWNER2, [OWNER1], "call me", OWNER1, deleted="Deleted"),  # kept on P2
                _call(at(2024, 1, 7, 9, 2), OWNER1, OWNER2, 120),                                   # also on P2
                _m(at(2024, 1, 8, 10, 0), ANA, [OWNER1], "ok", OWNER1),                            # P1 only
                _m(at(2024, 1, 8, 10, 0), ANA, [OWNER1], "ok", OWNER1),                            # twice on P1
                _m(at(2024, 1, 20, 10, 0), ANA, [OWNER1], "late", OWNER1)])
            p2, _ = phone(c, case, label="P2", owner=OWNER2, events=[
                _m(at(2024, 1, 5, 11, 40), OWNER2, [OWNER1], "Sent you the invoice", OWNER2),
                _m(at(2024, 1, 6, 9, 14), OWNER2, [OWNER1], "call me", OWNER2),
                _call(at(2024, 1, 7, 9, 2), OWNER1, OWNER2, 120),
                _m(at(2024, 1, 9, 11, 15), OWNER2, [OWNER1], "Did you send it?", OWNER2),           # not on P1
                _m(at(2024, 1, 9, 11, 16), OWNER2, [OWNER3], "to P3's owner", OWNER2),             # P3 has no span here
                _m(at(2024, 1, 30, 9, 0), OWNER2, [OWNER1], "after P1 ends", OWNER2)])             # outside P1's span
            p3, _ = phone(c, case, label="P3", owner=OWNER3, events=[
                _m(at(2024, 3, 1, 9, 0), ANA, [OWNER3], "much later", OWNER3)])
        yield {"engine": engine, "case": str(case), "p1": str(p1), "p2": str(p2), "p3": str(p3)}


def _f(w, **kw):
    from services.phone.timeline_lens import TimelineLensFilter
    return TimelineLensFilter.model_validate({"case_id": w["case"], "lens_kinds": ["messages", "calls"], **kw})


def _rows(c, f):
    from services.phone import timeline_lens as TL
    idx = TL.index(c, f)
    out = []
    for d in idx["items"]:
        out += TL.window(c, f, snapshot_token=idx["snapshot"], day=d["day"])["items"]
    return idx, out


def test_a_message_on_two_phones_is_one_row_and_the_count_says_so(world):
    with world["engine"].connect() as c:
        every, rows_every = _rows(c, _f(world))
        once, rows = _rows(c, _f(world, copies_across="once"))
    assert every["total"] == 13
    # the invoice, "call me" and the call are on both: three rows fewer; "ok" twice on one phone stays twice
    assert once["total"] == 10 == len(rows)
    assert sum(1 for r in rows if r.get("body") == "ok") == 2
    invoice = [r for r in rows if r.get("body") == "Sent you the invoice"]
    assert len(invoice) == 1
    held = [h["extraction_id"] for h in invoice[0]["held_on"]]
    assert held[0] == invoice[0]["phone"]["extraction_id"] and sorted(held) == sorted([world["p1"], world["p2"]])
    assert all("held_on" not in r for r in rows_every)


def test_deleted_on_one_phone_and_kept_on_another_is_marked(world):
    with world["engine"].connect() as c:
        _, rows = _rows(c, _f(world, copies_across="once"))
    r = next(r for r in rows if r.get("body") == "call me")
    tags = {h["extraction_id"]: h["tag"] for h in r["held_on"]}
    assert r["differences"] == [{"code": "deleted", "words": "Deleted on %s, kept on %s" % (
        tags[world["p1"]], tags[world["p2"]])}]


def test_a_message_between_two_owners_missing_from_one_phone_is_marked_only_inside_its_span(world):
    with world["engine"].connect() as c:
        _, rows = _rows(c, _f(world, copies_across="once"))
    by = {r["body"]: r for r in rows if r.get("body")}
    tag = {h["extraction_id"]: h["tag"] for h in by["Sent you the invoice"]["held_on"]}
    t1, t2 = tag[world["p1"]], tag[world["p2"]]
    assert by["Did you send it?"]["differences"] == [{"code": "missing", "words": "On %s only, not on %s" % (t2, t1)}]
    assert by["after P1 ends"]["differences"] == []      # P1 records nothing after 20 Jan: no claim
    assert by["to P3's owner"]["differences"] == []      # P3's messages start in March
    assert by["ok"]["differences"] == []                 # Ana owns no phone here


def test_phones_out_of_scope_are_neither_merged_nor_named(world):
    with world["engine"].connect() as c:
        idx, rows = _rows(c, _f(world, copies_across="once", phones=[world["p2"], world["p3"]]))
    assert idx["total"] == 7
    inv = next(r for r in rows if r.get("body") == "Sent you the invoice")
    assert [h["extraction_id"] for h in inv["held_on"]] == [world["p2"]]
    assert next(r for r in rows if r.get("body") == "Did you send it?")["differences"] == []


def test_a_filter_matching_only_one_copy_keeps_that_copy(world):
    with world["engine"].connect() as c:
        idx, rows = _rows(c, _f(world, copies_across="once", deleted_states=["Deleted", "Trash"]))
    assert idx["total"] == 1
    assert rows[0]["body"] == "call me" and rows[0]["phone"]["extraction_id"] == world["p1"]
    assert len(rows[0]["held_on"]) == 2


def test_the_facet_counts_follow_the_one_row_rule(world):
    from services.phone import phone_home as H
    with world["engine"].connect() as c:
        out = H.facets(c, _f(world, copies_across="once"), "kinds")
    assert sum(k["count"] for k in out["kinds"] if k["key"] in ("messages", "calls")) == 10
