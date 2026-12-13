"""A phone's App use, Navigation, Accounts and Saved passwords lists (cf-phoneapps B to E), and the two kinds they
add to the one kinds list (``app_use``, ``navigation``).

The phone is built through the real interpreter (``sweep.interpret_one``) from invented report records, so every
derived table the lists read is filled the way a real reading fills it. Invented data only.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from services.financial.decisions import Actor
from services.phone import app_activity as A
from services.phone import chronology, corrections, day_words, ids, registry, sensitive, sweep
from services.phone import timeline_lens as TL
from tests.phone_pg import fld, fresh_engine, make_case, make_extraction, model, needs_template, refs


def _t(h, mi=0):
    return datetime(2024, 3, 8, h, mi, tzinfo=timezone.utc)


def _stamp(ordinal, field_pos, field, mt, instant):
    return {"o": ordinal, "bp": "%d.0" % field_pos, "mt": mt, "fn": field, "ot": instant.isoformat(), "i": instant,
            "os": "explicit", "off": 0, "ft": None, "lw": None}


def _rec(ordinal, type_name, fields, times=(), parent=None, top=None):
    """(record row, stamps); ``times``: {field name: instant}, each a TimeStamp field appended in order."""
    fs = list(fields)
    stamps = []
    for name, inst in dict(times).items():
        stamps.append(_stamp(ordinal, len(fs), name, type_name, inst))
        fs.append(fld(name, ("TimeStamp", inst.isoformat())))
    return (ordinal, parent, ordinal if top is None else top, model(type_name, fs)), stamps


SECRETS = ("synthetic-account-secret", "synthetic-login-secret", "synthetic-token-secret", "synthetic-wifi-secret")


def _phone_records():
    S = ("String", )
    out = [
        # app use
        _rec(0, "AppsUsageLog", [fld("Identifier", ("String", "com.example.chat")), fld("Action", ("AppAction", "Launch")),
                                 fld("Source", ("String", "Biome"))], {"StartTime": _t(9), "EndTime": _t(9, 4)}),
        _rec(1, "InstalledApplication", [fld("Identifier", ("String", "com.example.chat")),
                                         fld("Name", ("String", "Example Chat"))]),
        _rec(2, "ApplicationUsage", [fld("Name", ("String", "Example Maps")), fld("ActiveTime", ("TimeSpan", "00:04:12")),
                                     fld("BackgroundTime", ("TimeSpan", "00:01:00")), fld("LaunchCount", ("Int32", "3")),
                                     fld("Source", ("String", "Screen Time"))], {"StartTime": _t(8)}),
        _rec(3, "DeviceEvent", [fld("EventType", ("DeviceEventTypes", "DisplayOnOff")), fld("Value", ("String", "Display on")),
                                fld("Source", ("String", "Biome"))], {"StartTime": _t(8, 59)}),
        _rec(4, "DeviceEvent", [fld("EventType", ("DeviceEventTypes", "TextInput")), fld("Value", ("String", "Changed"))],
             {"StartTime": _t(9, 1)}),
        # navigation: a trip from a start to an end place, each with a position
        _rec(5, "Journey", [fld("Name", ("String", "Synthetic trip")), fld("Source", ("String", "Apple Maps")),
                            refs("FromPoint", 6, kind="modelField"), refs("ToPoint", 8, kind="modelField")],
             {"StartTime": _t(10), "EndTime": _t(10, 25)}),
        _rec(6, "Location", [fld("Name", ("String", "Synthetic start")), refs("Position", 7, kind="modelField")],
             parent=5, top=5),
        _rec(7, "Coordinate", [fld("Latitude", ("Double", "38.9")), fld("Longitude", ("Double", "-77.03"))],
             parent=6, top=5),
        _rec(8, "Location", [fld("Name", ("String", "Synthetic end")), refs("Position", 9, kind="modelField")],
             parent=5, top=5),
        _rec(9, "Coordinate", [fld("Latitude", ("Double", "38.95")), fld("Longitude", ("Double", "-77.1"))],
             parent=8, top=5),
        _rec(10, "SearchedItem", [fld("Value", ("String", "synthetic diner")), fld("Source", ("String", "Waze"))],
             {"TimeStamp": _t(9, 50)}),
        _rec(11, "SearchedItem", [fld("Value", ("String", "synthetic recipe")), fld("Source", ("String", "Safari"))],
             {"TimeStamp": _t(9, 55)}),
        _rec(12, "Location", [fld("Name", ("String", "Synthetic diner")), fld("Source", ("String", "Google Maps")),
                              refs("Position", 13, kind="modelField")], {"TimeStamp": _t(10, 30)}),
        _rec(13, "Coordinate", [fld("Latitude", ("Double", "38.96")), fld("Longitude", ("Double", "-77.11"))],
             parent=12, top=12),
        _rec(14, "Location", [fld("Source", ("String", "Native Locations")), refs("Position", 15, kind="modelField")],
             {"TimeStamp": _t(11)}),
        _rec(15, "Coordinate", [fld("Latitude", ("Double", "38.97")), fld("Longitude", ("Double", "-77.12"))],
             parent=14, top=14),
        # accounts and secrets
        _rec(16, "UserAccount", [fld("ServiceType", ("String", "Example Chat")), fld("Username", ("String", "synthetic.user")),
                                 fld("Password", ("String", SECRETS[0])), refs("Entries", 17)]),
        _rec(17, "UserID", [fld("Value", ("String", "uid-555"))], parent=16, top=16),
        _rec(18, "Password", [fld("Service", ("String", "example.com")), fld("Account", ("String", "synthetic@example.com")),
                              fld("Data", ("String", SECRETS[1])), fld("Type", ("PasswordType", "Default"))]),
        _rec(19, "Password", [fld("Service", ("String", "example-sync")), fld("Data", ("String", SECRETS[2])),
                              fld("Type", ("PasswordType", "Token"))]),
        _rec(20, "Contact", [fld("Name", ("String", "Synthetic Contact")), refs("Entries", 21)]),
        _rec(21, "UserID", [fld("Value", ("String", "someone-else"))], parent=20, top=20),
        _rec(22, "WirelessNetwork", [fld("SSId", ("String", "SyntheticNet")), fld("Password", ("String", SECRETS[3]))]),
    ]
    return [r for r, _ in out], [s for _, ss in out for s in ss]


@pytest.fixture(scope="module")
def world():
    with fresh_engine() as engine:
        with engine.begin() as c:
            registry.apply_seed(c)
            case = make_case(c)
            c.execute(text("INSERT INTO case_display_settings (case_id, time_zone, updated_by) VALUES (:c, 'UTC', "
                           "(SELECT owner_user_id FROM cases WHERE id = :c))"), {"c": case})
            records, stamps = _phone_records()
            ext = make_extraction(c, case, records, timestamps=stamps)
        assert sweep.interpret_one(engine, ext)["status"] == "done"
        uid = {o: str(ids.record_uid(ext, 0, o)) for o in range(23)}
        yield {"engine": engine, "case": str(case), "ext": str(ext), "uid": uid}


def _run(world, fn, *a, **kw):
    with world["engine"].connect() as c:
        return fn(c, world["case"], world["ext"], *a, **kw)


@needs_template
def test_app_use_lists_launches_summaries_and_screen_events_in_time_order(world):
    out = _run(world, A.timed, "app_use")
    u = world["uid"]
    assert [r["record_uid"] for r in out["rows"]] == [u[2], u[3], u[0]]
    assert out["total"] == 3 and {p["key"]: p["count"] for p in out["parts"]} == {"app": 1, "summary": 1, "screen": 1}
    summary, screen, launch = out["rows"]
    # the app's name from the phone's own installed-app record, said so; the report's id kept
    assert (launch["app"], launch["app_from"], launch["app_id"]) == ("Example Chat", "installed_apps", "com.example.chat")
    assert (launch["what"], launch["duration"], launch["source"]) == ("Opened", "4 min", "Biome")
    assert launch["end"]["time_field"] == "EndTime"
    assert summary["app"] == "Example Maps" and summary["app_from"] == "report"
    assert summary["state"] == "In use on screen 4 min 12 s, in the background 1 min, opened 3 times"
    # the report's own words for a screen event; typing is not a screen, lock or power event
    assert screen["what"] == "Display on"


@needs_template
def test_app_use_between_two_times_and_without_screen_events(world):
    u = world["uid"]
    out = _run(world, A.timed, "app_use", start="2024-03-08T08:30", end="2024-03-08T09:30")
    assert [r["record_uid"] for r in out["rows"]] == [u[3], u[0]] and out["total"] == 2
    out = _run(world, A.timed, "app_use", screen=False)
    assert [r["record_uid"] for r in out["rows"]] == [u[2], u[0]]
    with pytest.raises(A.BadRequest):
        _run(world, A.timed, "app_use", start="2024-03-09T00:00", end="2024-03-08T00:00")


@needs_template
def test_app_use_pages_with_a_cursor_and_never_repeats_a_row(world):
    first = _run(world, A.timed, "app_use", limit=2)
    assert len(first["rows"]) == 2 and first["next_cursor"]
    second = _run(world, A.timed, "app_use", limit=2, cursor=first["next_cursor"])
    assert [r["record_uid"] for r in first["rows"] + second["rows"]] == [world["uid"][o] for o in (2, 3, 0)]
    assert second["next_cursor"] is None
    with pytest.raises(A.StaleWindow):
        _run(world, A.timed, "app_use", limit=2, cursor=first["next_cursor"], screen=False)


@needs_template
def test_navigation_lists_trips_maps_searches_and_maps_places_with_their_positions(world):
    u = world["uid"]
    out = _run(world, A.timed, "navigation")
    assert [r["record_uid"] for r in out["rows"]] == [u[10], u[5], u[12]]
    assert {p["key"]: p["count"] for p in out["parts"]} == {"trip": 1, "search": 1, "place": 1}
    search, trip, place = out["rows"]
    assert (search["what"], search["app"]) == ("synthetic diner", "Waze")
    assert (trip["what"], trip["duration"], trip["app"]) == ("Synthetic trip", "25 min", "Apple Maps")
    assert [(g["role"], g["words"], g["lat"], g["lon"]) for g in trip["legs"]] == [
        ("from", "Synthetic start", 38.9, -77.03), ("to", "Synthetic end", 38.95, -77.1)]
    assert [(p["lat"], p["lon"]) for p in place["positions"]] == [(38.96, -77.11)]


@needs_template
def test_accounts_lists_each_apps_accounts_and_login_names_not_contacts_ids(world):
    u = world["uid"]
    out = _run(world, A.accounts)
    assert {r["record_uid"]: (r["app"], r["account"], r["part"]) for r in out["rows"]} == {
        u[16]: ("Example Chat", "synthetic.user", "account"), u[18]: ("example.com", "synthetic@example.com", "login")}
    acct = next(r for r in out["rows"] if r["record_uid"] == u[16])
    assert acct["also"] == ["uid-555"]
    assert "someone-else" not in json.dumps(out) and out["all"] == 2
    found = _run(world, A.accounts, q="UID-555")
    assert [r["record_uid"] for r in found["rows"]] == [u[16]] and found["total"] == 1
    # no secret is ever in the accounts list
    assert not any(s in json.dumps(out) for s in SECRETS)


@needs_template
def test_saved_passwords_are_masked_and_showing_one_is_recorded(world):
    u = world["uid"]
    out = _run(world, A.passwords)
    assert {r["record_uid"] for r in out["rows"]} == {u[16], u[18], u[19], u[22]}
    assert not any(s in json.dumps(out) for s in SECRETS)
    assert all(x["masked"] == sensitive.MASK for r in out["rows"] for x in r["secrets"])
    token = next(r for r in out["rows"] if r["record_uid"] == u[19])
    assert token["what"] == "Token" and token["secrets"] == [{"field": "Data", "index": 0, "masked": sensitive.MASK}]
    assert out["shown"] == []
    with Session(world["engine"]) as db:
        actor = Actor(name="Synthetic Reviewer", email="reviewer@example.invalid", user_id=None)
        got = sensitive.reveal(db, world["case"], u[18], "Data", 0, actor)
        db.commit()
    assert got["value"] == SECRETS[1]
    out = _run(world, A.passwords)
    assert [(s["record_uid"], s["field"], s["by"]) for s in out["shown"]] == [(u[18], "Data", "Synthetic Reviewer")]
    assert not any(s in json.dumps(out) for s in SECRETS)


@needs_template
def test_the_phone_page_counts_equal_each_lists_total(world):
    c = _run(world, A.counts)["counts"]
    assert c == {"app_use": _run(world, A.timed, "app_use")["total"],
                 "navigation": _run(world, A.timed, "navigation")["total"],
                 "accounts": _run(world, A.accounts)["all"], "passwords": _run(world, A.passwords)["all"]}
    assert c == {"app_use": 3, "navigation": 3, "accounts": 2, "passwords": 4}


@needs_template
def test_a_corrected_account_name_is_listed_by_its_correction_with_the_original_kept(world):
    u = world["uid"]
    with Session(world["engine"]) as db:
        uid, email = db.execute(text("SELECT u.id, u.email FROM users u JOIN cases k ON k.owner_user_id = u.id WHERE "
                                     "k.id = :c"), {"c": world["case"]}).one()
        corrections.correct_value(db, case_id=world["case"], record_uid=u[18], field_path="Account",
                                  corrected_text="synthetic.corrected@example.com", reason="misread",
                                  actor=Actor(name="Synthetic Reviewer", email=email, user_id=uid))
        db.commit()
    try:
        row = next(r for r in _run(world, A.accounts)["rows"] if r["record_uid"] == u[18])
        assert row["account"] == "synthetic.corrected@example.com"
        assert row["corrected"] == {"Account": "synthetic@example.com"}
        assert [r["record_uid"] for r in _run(world, A.accounts, q="synthetic.corrected")["rows"]] == [u[18]]
    finally:
        with world["engine"].begin() as c:
            c.execute(text("DELETE FROM phone_value_corrections WHERE record_uid = :u"), {"u": u[18]})


@needs_template
def test_app_use_and_navigation_are_kinds_of_their_own_in_the_one_kinds_list(world):
    u = world["uid"]
    # no time-meaning rule is loaded in this database, so say which times are when something happened, as the rules do
    with world["engine"].begin() as c:
        c.execute(text("UPDATE phone_time_values SET is_event_time = true WHERE case_id = :c AND field_name IN "
                       "('StartTime', 'TimeStamp')"), {"c": world["case"]})
    with world["engine"].connect() as c:
        rows = dict(c.execute(text("SELECT t.record_uid::text, %s FROM pv_timeline_entry t WHERE t.case_id = :c AND "
                                   "t.is_event_time" % TL._kind_sql()), {"c": world["case"],
                                                                     "nav_uids": TL.nav_uids(c, world["case"])}).fetchall())
        assert (rows[u[0]], rows[u[2]]) == ("app_use", "app_use")
        assert (rows[u[5]], rows[u[10]]) == ("navigation", "navigation")
        # a maps app's place is navigation; a place the phone's own history keeps is a location; a Safari search is web
        assert rows[u[12]] == "navigation"
        assert (rows[u[11]], rows[u[14]], rows[u[3]]) == ("web", "locations", "device")
        # Day by day counts navigation and app use as the phone's lists do, and lists them when ticked
        d = chronology.days(c, world["case"], [world["ext"]], kinds=["navigation"])
        kinds = {k["key"]: k["count"] for k in d["kinds"]}
        assert kinds["navigation"] == A.timed(c, world["case"], world["ext"], "navigation")["total"] == 3
        assert kinds["app_use"] == 2
        day = chronology.day(c, world["case"], [world["ext"]], "2024-03-08", kinds=["navigation"])
        assert {it["record_uid"] for it in day["items"]} == {u[5], u[10], u[12]}
    assert TL.KIND_WORDS["app_use"] == "App use" and TL.KIND_WORDS["navigation"] == "Navigation"


def test_day_rows_name_the_app_and_say_the_screen_event():
    who, what = day_words.other_words("AppsUsageLog", "app_use", {"Identifier": "com.example.chat", "Source": "Biome"},
                                      None, None)
    assert (who, what) == ("App use in Biome", "com.example.chat")
    who, what = day_words.other_words("DeviceEvent", "device", {"Value": "Display on", "Source": "Biome"}, None, None)
    assert what == "Display on"


def test_durations_and_report_time_spans_read_plainly():
    assert A.duration_words(252) == "4 min 12 s" and A.duration_words(3600 * 2 + 60) == "2 h 1 min"
    assert A._span_seconds("1.02:03:04") == 93784 and A._span_seconds("not a span") is None
