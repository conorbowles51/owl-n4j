"""Phones redesign screens 3 (one person across every phone) and 4 (around a moment). Invented data only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from services.phone import compare as C
from services.phone import moment as MO
from services.phone import person_across as PA
from tests.phone_pg import fresh_engine, make_case
from tests.phone_streams_fixture import at, phone

PRIYA, MARISOL, DORIAN = "phone:+12025550101", "phone:+12025550102", "phone:+12025550103"


def _m(instant, body, sender, recip, owner, deleted="Intact", app="WhatsApp"):
    return dict(kind="message", instant=instant, body=body, app=app, thread="t-%s-%s" % tuple(sorted((sender, recip))),
                deleted_state=deleted, direction="outgoing" if sender == owner else "incoming",
                parties=[(sender, "sender", sender == owner, None, None), (recip, "recipient", recip == owner, None, None)])


T0 = at(2024, 3, 11, 9, 0)


def _case(c):
    case = make_case(c)
    shared = _m(T0, "can you cover the front desk at two", PRIYA, DORIAN, PRIYA)
    x, _ = phone(c, case, label="P1", owner=PRIYA, contacts={DORIAN: "Dorian (office)"}, events=[
        shared, _m(T0 + timedelta(days=5), "last thing on this phone ok", PRIYA, MARISOL, PRIYA)])
    y, _ = phone(c, case, label="P2", owner=MARISOL, contacts={DORIAN: "D Pell"}, events=[
        _m(T0 + timedelta(days=1), "checks are in the drawer now", MARISOL, DORIAN, MARISOL),
        _m(T0 + timedelta(days=2), "transfer went through fine", DORIAN, MARISOL, MARISOL)])
    z, _ = phone(c, case, label="P3", owner=DORIAN, events=[
        _m(T0, "can you cover the front desk at two", PRIYA, DORIAN, DORIAN),
        _m(T0 + timedelta(minutes=1), "leave me your login please", DORIAN, PRIYA, DORIAN),     # missing on P1
        _m(T0 + timedelta(days=9), "after her phone stopped recording", DORIAN, PRIYA, DORIAN),  # outside P1's span
        _m(T0 + timedelta(days=1), "checks are in the drawer now", MARISOL, DORIAN, DORIAN, deleted="Deleted"),
        _m(T0 + timedelta(days=2, seconds=30), "transfer went through fine", DORIAN, MARISOL, DORIAN)])
    return case, str(x), str(y), str(z)


@pytest.fixture
def engine():
    with fresh_engine() as e:
        yield e


def test_match_pairs_is_the_set_compare_counts():
    ev = (lambda e, t, body, d: SimpleNamespace(extraction_id=e, kind="message", app="WhatsApp", at=T0 + timedelta(
        seconds=t), body=body, d=None, direction=d))
    evs = [ev("a", 0, "hello there friend", "outgoing"), ev("b", 5, "hello there friend", "incoming"),
           ev("a", 600, "something else entirely", "outgoing"), ev("b", 4000, "something else entirely", "incoming")]
    assert C.match_pairs(evs, "a", "b") == [(0, 1)]
    assert C.match(evs, "a", "b") == {0, 1}


def test_person_across_every_phone(engine):
    with engine.begin() as c:
        case, x, y, z = _case(c)
        out = PA.person_across(c, case, [DORIAN])
    assert sorted(p["extraction_id"] for p in out["phones"]) == sorted([x, y, z])
    cards = {p["extraction_id"]: p for p in out["phones"]}
    assert sorted((p["tag"], p["tag_number"]) for p in out["phones"]) == [("PH1", 1), ("PH2", 2), ("PH3", 3)]
    assert cards[x]["saved_as"] == ["Dorian (office)"] and cards[y]["saved_as"] == ["D Pell"]
    assert cards[z]["is_own"] and not cards[x]["is_own"]
    assert (cards[x]["messages"], cards[y]["messages"], cards[z]["messages"]) == (1, 2, 5)
    # five contacts: the shared one, two only on P3, and two P2 and P3 both hold
    assert out["records_total"] == 5 and out["summary"]["messages"] == 5
    on = sorted(tuple(sorted(r["on"])) for r in out["records"])
    assert on == sorted(tuple(sorted(t)) for t in [(x, z), (z,), (z,), (y, z), (y, z)])
    d = {k["code"]: k for k in out["differs"]}
    assert (d["missing"]["n"], d["missing"]["explained"]) == (2, 1)
    lab = {p["extraction_id"]: p["label"] for p in out["phones"]}
    assert d["deleted"]["n"] == 1 and "1 deleted on %s and still on %s." % (lab[z], lab[y]) == d["deleted"]["body"]
    assert d["names"]["n"] == 2
    assert d["clocks"]["n"] == 1
    assert out["next_steps"][0]["code"] == "open_unexplained" and out["next_steps"][0]["filter"] == "missing_unexplained"
    assert {s["code"] for s in out["next_steps"]} >= {"open_deleted", "open_clocks", "compare", "export"}
    assert {tuple(sorted(s["on"])): s["messages"] for s in out["compare"]} == {
        tuple(sorted((x, z))): 1, tuple(sorted((y, z))): 2, (z,): 2}


def test_each_difference_opens_its_records(engine):
    with engine.begin() as c:
        case, x, y, z = _case(c)
        unexplained = PA.person_across(c, case, [DORIAN], only="missing_unexplained")
        recorded = PA.person_across(c, case, [DORIAN], only="missing_not_recording")
        deleted = PA.person_across(c, case, [DORIAN], only="deleted")
        with pytest.raises(ValueError):
            PA.person_across(c, case, [DORIAN], only="anything")
    assert [r["row"]["body"] for r in unexplained["records"]] == ["leave me your login please"]
    assert [r["row"]["body"] for r in recorded["records"]] == ["after her phone stopped recording"]
    assert deleted["records_total"] == 1 and deleted["records"][0]["deleted_on"] == [z]
    assert unexplained["contacts_total"] == 5


def test_between_two_people_and_phone_scope(engine):
    with engine.begin() as c:
        case, x, y, z = _case(c)
        pair = PA.person_across(c, case, [DORIAN], with_keys=[MARISOL])
        two = PA.person_across(c, case, [DORIAN], phones=[x, z])
        with pytest.raises(PA.NotInCase):
            PA.person_across(c, case, [DORIAN], phones=["00000000-0000-0000-0000-000000000000"])
    assert pair["records_total"] == 2 and pair["with"]["keys"] == [MARISOL]
    assert sorted(p["extraction_id"] for p in two["phones"]) == sorted([x, z]) and two["records_total"] == 5


def test_not_recording_stretches_merge_hours_and_clip(monkeypatch):
    from services.phone import timeline_lens
    a, b = at(2024, 3, 12, 9, 30), at(2024, 3, 12, 12, 15)
    hours = {at(2024, 3, 12, h) for h in (9, 10, 12)}
    monkeypatch.setattr(timeline_lens, "_no_data_hours", lambda conn, ext, s, e: hours)
    got = MO.not_recording(None, "p", a, b)
    assert got == [{"start": a, "end": at(2024, 3, 12, 11)}, {"start": at(2024, 3, 12, 12), "end": b}]


def test_strip_reads_together_apart_and_unknown():
    a = at(2024, 3, 12, 9)
    eps = [{"kind": "together", "start": a + timedelta(minutes=5), "end": a + timedelta(minutes=25), "breadth": "tight"},
           {"kind": "apart", "start": a + timedelta(minutes=65), "end": a + timedelta(minutes=85), "breadth": None}]
    s = [x["state"] for x in MO.strip(eps, a, a + timedelta(hours=2), slots=4)]
    assert s == ["together", "unknown", "apart", "unknown"]
    assert MO.hm(at(2024, 3, 13, 1), a, a + timedelta(days=2)) == "Mar 13, 1:00 AM"


def test_moment_lanes_and_records_on_every_phone(engine):
    with engine.begin() as c:
        case, x, y, z = _case(c)
        out = MO.moment(c, case, T0.isoformat(), (T0 + timedelta(hours=3)).isoformat())
        with pytest.raises(ValueError):
            MO.moment(c, case, T0.isoformat(), (T0 + timedelta(days=8)).isoformat())
    # P2's records start the next day: by default only the phones that cover the window are in it
    assert sorted(p["extraction_id"] for p in out["phones"]) == sorted([x, z])
    assert len(out["pairs"]) == 1 and all(len(p["strip"]) == MO.STRIP_SLOTS for p in out["pairs"])
    msgs = [r for r in out["records"] if r["kind"] == "message"]
    assert [sorted(r["on"]) for r in msgs] == [sorted([x, z]), [z]]
    assert out["summary"].startswith("2 records in this window on 2 phones.")
    # the day in words as every phone screen writes it (03 D-6, en-US)
    assert [s["title"] for s in out["next_steps"] if s["code"] == "wider"] == ["Widen to the whole of March 11, 2024"]
    with engine.begin() as c:
        every = MO.moment(c, case, T0.isoformat(), (T0 + timedelta(hours=3)).isoformat(), phones=[x, y, z])
    assert len(every["pairs"]) == 3
    counts = {p["extraction_id"]: p["counts"]["messages"] for p in every["phones"]}
    assert counts == {x: 1, y: 0, z: 2}


def test_moment_names_the_phones_that_do_not_cover_it_and_why(engine):
    with engine.begin() as c:
        case, x, y, z = _case(c)
        out = MO.moment(c, case, T0.isoformat(), (T0 + timedelta(hours=3)).isoformat())
    cov = {p["extraction_id"]: p for p in out["coverage"]["phones"]}
    assert [cov[e]["covers"] for e in (x, y, z)] == [True, False, True]
    assert cov[y]["reason"] == "later" and cov[y]["words"].startswith("Starts later: its first record is from ")
    assert out["coverage"]["line"] == "2 of the 3 phones cover this time; %s starts later." % cov[y]["tag"]
    assert out["outside"] is False


def test_a_window_outside_every_phone_opens_nothing_and_offers_a_moment_inside(engine):
    with engine.begin() as c:
        case, x, y, z = _case(c)
        out = MO.moment(c, case, (T0 + timedelta(days=30)).isoformat(), (T0 + timedelta(days=30, hours=4)).isoformat())
        pick = MO.picker(c, case)
    assert out["outside"] is True and out["records"] == [] and out["phones"] == []
    assert out["coverage"]["line"].startswith("0 of the 3 phones cover this time;")
    # every phone covers 12 to 13 March; the suggestion is the latest message in that stretch
    s = datetime.fromisoformat(pick["suggest"].replace("Z", "+00:00"))
    assert T0 + timedelta(days=1) <= s <= T0 + timedelta(days=2)
    assert out["suggest"] == pick["suggest"]
    assert [p["extraction_id"] for p in pick["phones"]] == [x, y, z] or sorted(p["extraction_id"] for p in pick["phones"]) == sorted([x, y, z])


def test_the_moment_says_what_it_was_opened_from_and_where_each_phone_was(engine):
    with engine.begin() as c:
        case, x, y, z = _case(c)
        first = MO.moment(c, case, T0.isoformat(), (T0 + timedelta(hours=3)).isoformat())
        rec = next(r for r in first["records"] if r["text"] == "can you cover the front desk at two")["record_uids"][0]
        out = MO.moment(c, case, (T0 - timedelta(hours=1)).isoformat(), (T0 + timedelta(hours=1)).isoformat(),
                        at=T0.isoformat(), from_record=rec)
    assert out["opened_from"]["record_uid"] == rec
    assert out["opened_from"]["words"].startswith("Opened from the message \u201ccan you cover the front desk at two\u201d")
    assert out["at"].startswith("2024-03-11T09:00")
    assert [w["words"] for w in out["where"]] == ["No place recorded between 8:00 AM and 9:59 AM."] * 2


@pytest.fixture
def api(engine):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import text
    from sqlalchemy.orm import sessionmaker

    from postgres.models.enums import GlobalRole
    from postgres.models.user import User
    from postgres.session import get_db
    from routers.phones import router
    from routers.users import get_current_db_user
    with engine.begin() as c:
        case, x, y, z = _case(c)
        owner = c.execute(text("SELECT owner_user_id FROM cases WHERE id = :c"), {"c": case}).scalar()
        email = c.execute(text("SELECT email FROM users WHERE id = :u"), {"u": owner}).scalar()
    Session = sessionmaker(bind=engine)
    app = FastAPI()
    app.include_router(router)

    def db():
        s = Session()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_current_db_user] = lambda: User(id=owner, email=email, name="synthetic",
                                                                 global_role=GlobalRole.user)
    with TestClient(app) as client:
        yield client, str(case), x, z


def test_routes_answer_and_refuse_in_plain_words(api):
    client, case, x, z = api
    r = client.get("/api/phones/person-across", params={"case_id": case, "people": DORIAN, "phones": "%s,%s" % (x, z)})
    assert r.status_code == 200, r.text
    assert r.json()["records_total"] == 5 and len(r.json()["phones"]) == 2
    r = client.get("/api/phones/person-across", params={"case_id": case, "people": DORIAN, "only": "nonsense"})
    assert r.status_code == 422 and r.json()["detail"].startswith("Unknown list")
    r = client.get("/api/phones/person-across", params={"case_id": case, "people": DORIAN,
                                                        "phones": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404
    r = client.get("/api/phones/moment", params={"case_id": case, "from": T0.isoformat(),
                                                 "to": (T0 + timedelta(hours=3)).isoformat()})
    assert r.status_code == 200, r.text
    assert len(r.json()["pairs"]) == 1
    r = client.get("/api/phones/moment/picker", params={"case_id": case})
    assert r.status_code == 200 and r.json()["suggest"]
    r = client.get("/api/phones/moment", params={"case_id": case, "from": T0.isoformat(),
                                                 "to": (T0 + timedelta(days=9)).isoformat()})
    assert r.status_code == 422 and r.json()["detail"] == "Choose a window of 7 days or less."


def test_every_pair_reads_each_phone_once(engine, monkeypatch):
    """25 Nov: 91 pairs on a 14-phone case took 23 minutes because each pair re-read the case's Wi-Fi sightings and
    both phones' towers and Bluetooth peers. Every pair is still compared; each read happens once per window."""
    from services.pattern_of_life import colocation as CO
    calls = {"towers": 0, "bssid": 0}
    real_t, real_b = CO._tower_obs, CO.bssid_inputs
    monkeypatch.setattr(CO, "_tower_obs", lambda *a, **k: (calls.__setitem__("towers", calls["towers"] + 1), real_t(*a, **k))[1])
    monkeypatch.setattr(CO, "bssid_inputs", lambda *a, **k: (calls.__setitem__("bssid", calls["bssid"] + 1), real_b(*a, **k))[1])
    with engine.begin() as c:
        case, x, y, z = _case(c)
        out = CO.compute_pairs(c, case, [x, y, z], T0, T0 + timedelta(hours=3))
    assert list(out) == [(x, y), (x, z), (y, z)]
    assert calls == {"towers": 3, "bssid": 1}


def test_only_rows_with_a_neighbour_on_another_phone_are_folded(monkeypatch):
    """A person with 21,886 messages on 14 phones: folding every text for every pair of phones took 44.6 s."""
    calls = []
    real = C.match_text
    monkeypatch.setattr(C, "match_text", lambda r: (calls.append(r.body), real(r))[1])
    r = (lambda e, t, body: SimpleNamespace(extraction_id=e, kind="message", app="WhatsApp", sort_instant=T0 + timedelta(
        seconds=t), body=body, call_duration_s=None, direction="outgoing" if e == "a" else "incoming", event_uid=body))
    rows = [r("a", 0, "hello there friend"), r("b", 3, "hello there friend"), r("a", 5000, "far from anything else")]
    groups = PA.contacts(rows, ["a", "b"])
    assert sorted(map(sorted, groups)) == [[0, 1], [2]]
    assert sorted(calls) == ["hello there friend", "hello there friend"]
