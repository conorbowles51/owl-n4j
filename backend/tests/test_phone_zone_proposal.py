"""The case time zone Loupe proposes from the phones' reports, and who settles each Set up item (users' notes,
1 Dec 2026). Pure: no database."""
from services.phone import setup_guide
from services.phone.streams import propose_zone


def test_phones_that_disagree_only_by_city_propose_their_shared_zone_not_utc():
    # The shape of the case the users read: Detroit once, New York three times, three reports with no zone.
    z = propose_zone(["America/Detroit", "America/New_York", "America/New_York", "America/New_York", None, None, None])
    assert z["name"] == "America/New_York" and z["basis"] == "proposed_from_reports" and z["confirmed"] is False
    assert z["note"] == ("Proposed from the phones' reports: 4 of 7 phones state Eastern Time; 3 state no time zone. "
                         "Confirm it or choose another.")
    assert z["proposal"]["agree"] == 4 and z["proposal"]["none"] == 3


def test_a_tie_between_zones_proposes_nothing_and_says_why():
    z = propose_zone(["America/New_York", "America/Chicago"])
    assert z["name"] == "UTC" and z["basis"] == "utc_default" and z["proposal"] is None
    assert "Central Time on 1 phone and Eastern Time on 1 phone" in z["note"]


def test_the_majority_zone_wins_and_the_others_are_named():
    z = propose_zone(["America/Los_Angeles", "America/Los_Angeles", "America/Chicago", "Not/AZone"])
    assert z["name"] == "America/Los_Angeles"
    assert z["note"] == ("Proposed from the phones' reports: 2 of 4 phones state Pacific Time; 1 states Central Time; "
                         "1 states a zone Loupe does not recognise. Confirm it or choose another.")


def test_no_zone_in_any_report_is_utc_with_the_reason_and_one_phone_speaks_for_itself():
    assert propose_zone([None, None])["note"].startswith("No phone report states a time zone.")
    assert propose_zone([])["note"] is None
    one = propose_zone(["America/Chicago"])
    assert one["name"] == "America/Chicago" and one["note"] == ("Proposed from the phone's report, which states Central "
                                                               "Time. Confirm it or choose another.")


def test_each_setup_item_says_who_decides_what_it_means_and_what_happens_if_left():
    owner = setup_guide.explain({"kind": "owner", "words": "x"}, "Eastern Time")
    zone = setup_guide.explain({"kind": "zone", "words": "x"}, "Eastern Time")
    readings = setup_guide.explain({"kind": "readings", "words": "x"}, "Eastern Time")
    assert owner["who"] == "investigator" and owner["waits"] and owner["means"] and owner["if_left"]
    assert zone["who"] == "investigator" and not zone["waits"] and "(Eastern Time)" in zone["if_left"]
    assert readings["who"] == "system_owner" and readings["who_words"] == "The system owner handles"
    # the overview links to Set up only for items that wait for an investigator
    assert setup_guide.needs_person([owner, zone, readings]) == 1
    for kind in setup_guide.GUIDE:
        e = setup_guide.explain({"kind": kind}, "UTC")
        assert "—" not in e["means"] + e["if_left"]


def test_a_tie_inside_one_zone_name_goes_to_the_usual_zone_and_an_unknown_zone_is_said():
    assert propose_zone(["America/Detroit", "America/New_York"])["name"] == "America/New_York"
    assert propose_zone(["Eastern"])["note"] == ("The time zone in the report is not one Loupe recognises. Times are "
                                                 "shown in UTC.")


def test_a_timeline_export_writes_times_in_the_case_zone_and_names_it():
    from services import timeline_view_service as tv
    events = [{"key": "a", "date": "2023-03-15T02:00:00Z", "time": None},
              {"key": "b", "date": "2023-03-14", "time": "14:30", "instant": "2023-03-14T19:07:12+00:00"},
              {"key": "c", "date": "2023-03-14", "time": "14:30"}]
    out = tv._localise_times(events, "America/New_York")
    assert (out[0]["date"], out[0]["time"]) == ("2023-03-14", "10:00 PM EDT")
    assert (out[1]["date"], out[1]["time"]) == ("2023-03-14", "3:07 PM EDT")
    assert out[2] == events[2]  # a time written without its zone stays as entered
    assert "Times are in Eastern Time." in tv._zone_preface("America/New_York")
