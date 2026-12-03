"""Day by day says who and what of each row in words (pd-day B): never "Location Synthetic Maps" or "A → B"."""
from __future__ import annotations

from services.phone import day_words as DW


def _p(name):
    return {"name": name, "identifier": None}


def test_a_message_names_its_app_and_the_other_side_by_direction():
    out = {"direction": "outgoing", "app": "WhatsApp", "from": _p("Priya Halloran"), "to": [_p("Nell")],
           "body": "at Fennick Market"}
    inc = dict(out, direction="incoming", **{"from": _p("Nell"), "to": [_p("Priya Halloran")]})
    assert DW.comm_words(out) == ("WhatsApp, to Nell", "at Fennick Market")
    assert DW.comm_words(inc) == ("WhatsApp, from Nell", "at Fennick Market")


def test_a_call_says_to_or_from_and_keeps_its_call_words():
    row = {"direction": "outgoing", "app": None, "from": _p("Priya"), "to": [_p("Nell Ashby")],
           "call": {"words": "Call, 2 min 4 s, Answered"}}
    assert DW.comm_words(row) == ("To Nell Ashby", "Call, 2 min 4 s, Answered")
    assert DW.comm_words(dict(row, direction="incoming", **{"from": _p("Dorian")}))[0] == "From Dorian"


def test_a_message_of_unknown_direction_names_both_sides():
    row = {"direction": "unknown", "app": "SMS", "from": _p("A"), "to": [_p("B")], "body": "x"}
    assert DW.comm_words(row) == ("SMS, A to B", "x")


def test_a_place_reads_its_address_and_source_never_the_record_type():
    who, what = DW.other_words("Location", "locations", {"Source": "Apple Maps", "Description": "1201 Chocolate Ave"},
                               "Location Apple Maps", None)
    assert (who, what) == ("Location from Apple Maps", "1201 Chocolate Ave")


def test_a_place_with_no_address_reads_its_position():
    where = {"lat": 40.0, "lon": -76.0, "radius_m": 20.0, "text": "40.00000, -76.00000 (within 20 m)"}
    who, what = DW.other_words("Location", "locations", {}, "Location Synthetic Maps", where)
    assert who == "Location from Synthetic Maps"
    assert what == "Near 40.00000, -76.00000 (within 20 m)"


def test_a_search_quotes_the_words_typed_and_a_maps_search_says_so():
    assert DW.other_words("SearchedItem", "web", {"Source": "Chrome", "Value": "bank cctv"}, None, None) == (
        "Search in Chrome", "“bank cctv”")
    assert DW.other_words("SearchedItem", "navigation", {"Source": "Waze", "Value": "Truist Bank"}, None, None)[0] == (
        "Maps search in Waze")


def test_a_web_page_reads_its_title_else_its_address():
    assert DW.other_words("VisitedPage", "web", {"Source": "Safari", "Url": "https://a.example"}, None, None) == (
        "Web page in Safari", "https://a.example")
    assert DW.other_words("VisitedPage", "web", {"Title": "Jobs", "Url": "https://a"}, None, None)[1] == "Jobs"


def test_a_phone_event_reads_its_plain_noun_not_its_type_name():
    who, _ = DW.other_words("DeviceConnectivity", "device", {}, "DeviceConnectivity Bluetooth", None)
    assert who == "Connection to another device in Bluetooth"
    assert "DeviceConnectivity" not in who
