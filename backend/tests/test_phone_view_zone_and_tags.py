"""pd-found A and D through the HTTP routes: each phone's short tag (PH1 · owner) in the case's capture order, and a
person's own view zone ("just for me") that moves their screens and nothing else. Synthetic phones only."""
from __future__ import annotations

import uuid

from sqlalchemy import text

from tests.phone_pg import needs_template
from tests.phone_streams_fixture import at, phone
from tests.test_phone_screens_router import api, msg, OWNER, ANA  # noqa: F401 - the shared synthetic fixture

pytestmark = needs_template


def _settings(cl, case):
    r = cl.get("/api/phones/settings", params={"case_id": case})
    assert r.status_code == 200, r.text
    return r.json()


def test_a_person_chooses_their_own_zone_and_the_case_zone_stays(api):  # noqa: F811
    cl, case = api["client"], api["case"]
    before = _settings(cl, case)
    assert before["own_zone"] is None
    assert before["effective"]["name"] == before["case_effective"]["name"] == "America/New_York"

    r = cl.put("/api/phones/settings/my-zone", json={"case_id": case, "time_zone": "America/Los_Angeles"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["own_zone"] == "America/Los_Angeles"
    assert got["effective"]["name"] == "America/Los_Angeles" and got["effective"]["basis"] == "own_view"
    assert got["effective"]["case"]["name"] == "America/New_York"
    assert got["case_effective"]["name"] == "America/New_York"
    # the case's own setting is untouched
    assert got["time_zone"] == before["time_zone"]

    # null goes back to the case's zone
    back = cl.put("/api/phones/settings/my-zone", json={"case_id": case, "time_zone": None}).json()
    assert back["own_zone"] is None and back["effective"]["name"] == "America/New_York"


def test_an_unknown_zone_is_refused(api):  # noqa: F811
    r = api["client"].put("/api/phones/settings/my-zone", json={"case_id": api["case"], "time_zone": "Mars/Olympus"})
    assert r.status_code == 422


def _days(cl, case):
    r = cl.post("/api/phones/streams/index", json={"case_id": api_case(case)})
    assert r.status_code == 200, r.text
    body = r.json()
    return body, [d["day"] for d in body["items"]]


def api_case(case):
    return case


def test_the_lists_follow_the_own_zone(api):  # noqa: F811
    """Messages at 19:07 UTC on 14 March and 03:30 UTC on 15 March: in New York both fall on 14 March; in UTC the
    second falls on 15 March. The list's days and its snapshot follow the person's own zone."""
    cl, case = api["client"], api["case"]
    body, days = _days(cl, case)
    assert "2023-03-15" not in days and "2023-03-14" in days
    cl.put("/api/phones/settings/my-zone", json={"case_id": case, "time_zone": "UTC"})
    body2, days2 = _days(cl, case)
    assert "2023-03-15" in days2 and "2023-03-14" in days2
    assert body2["snapshot"] != body["snapshot"]


def test_outside_a_screen_request_the_case_zone_is_used(api):  # noqa: F811
    """Exports, background work and other people never see one person's own zone."""
    from services.phone import streams, view_zone
    cl, case = api["client"], api["case"]
    cl.put("/api/phones/settings/my-zone", json={"case_id": case, "time_zone": "UTC"})
    owner_id = None
    with api["engine"].connect() as c:
        owner_id = c.execute(text("SELECT owner_user_id FROM cases WHERE id = CAST(:c AS uuid)"), {"c": case}).scalar()
        assert streams.case_zone(c, case)["name"] == "America/New_York"  # no request scope: the case's zone
        with view_zone.scoped(owner_id):
            assert streams.case_zone(c, case)["name"] == "UTC"
        with view_zone.scoped(uuid.uuid4()):  # someone else
            assert streams.case_zone(c, case)["name"] == "America/New_York"


def test_an_export_route_keeps_the_case_zone(api):  # noqa: F811
    from services.phone import view_zone
    seen = []
    real = view_zone.active_own_zone

    def spy(conn, case_id):
        got = real(conn, case_id)
        seen.append(got)
        return got
    cl, case = api["client"], api["case"]
    cl.put("/api/phones/settings/my-zone", json={"case_id": case, "time_zone": "UTC"})
    view_zone.active_own_zone = spy
    try:
        r = cl.post("/api/phones/exports/describe", json={"case_id": case, "filter": {"case_id": case}})
    finally:
        view_zone.active_own_zone = real
    assert r.status_code == 200, r.text
    assert r.json()["zone"] in ("America/New_York", "Eastern Time")
    assert "UTC" not in seen


def test_each_phone_has_a_stable_short_tag(api):  # noqa: F811
    cl, case = api["client"], api["case"]
    first = cl.get("/api/phones", params={"case_id": case}).json()["phones"]
    assert [p["tag"] for p in first] == ["PH1"]
    assert first[0]["short_name"].startswith("PH1 · ")
    # the owner's label names the phone by its tag too, for rows on screen (UXP-17)
    assert first[0]["owner"]["phone_tag"] == "PH1" and first[0]["owner"]["phone_label"] == first[0]["label"]
    with api["engine"].begin() as c:
        second, _ = phone(c, uuid.UUID(case), label="C4", owner="phone:+12025550999",
                          events=[msg(at(2023, 4, 1), "phone:+12025550999", [ANA])])
    after = {p["extraction_id"]: p for p in cl.get("/api/phones", params={"case_id": case}).json()["phones"]}
    assert after[first[0]["extraction_id"]]["tag"] == "PH1"  # a phone added later never renumbers the others
    assert after[str(second)]["tag"] == "PH2" and after[str(second)]["tag_number"] == 2


def test_tag_words_fall_back_in_order():
    from services.phone.records import tag_words
    assert tag_words("PH1", "Priya Halloran", "Work phone") == "PH1 · Priya Halloran"
    assert tag_words("PH2", None, "Work phone") == "PH2 · Work phone"
    assert tag_words("PH3", None, None) == "PH3 · owner not known"
    # an owner no person has set is a suggestion, never shown as fact
    assert tag_words("PH1", "Priya Halloran", None, confirmed=False) == "PH1 · Priya Halloran?"


def test_the_phone_summary_is_never_answered_from_another_zone(api):  # noqa: F811
    """The summary keeps one built answer per phone and answers 304 to a matching ETag; both follow the stamp, which
    carries the asker's own zone, so choosing a zone gives a new ETag and a fresh answer (pd-facts m120321585024473)."""
    cl, case, ext = api["client"], api["case"], api["ext"]
    url = "/api/phones/%s/profile" % ext
    first = cl.get(url, params={"case_id": case})
    assert first.status_code == 200, first.text
    etag = first.headers["ETag"]
    assert cl.get(url, params={"case_id": case}, headers={"If-None-Match": etag}).status_code == 304
    cl.put("/api/phones/settings/my-zone", json={"case_id": case, "time_zone": "UTC"})
    again = cl.get(url, params={"case_id": case}, headers={"If-None-Match": etag})
    assert again.status_code == 200 and again.headers["ETag"] != etag
    cl.put("/api/phones/settings/my-zone", json={"case_id": case, "time_zone": None})
    assert cl.get(url, params={"case_id": case}, headers={"If-None-Match": etag}).status_code == 304
