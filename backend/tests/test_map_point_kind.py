"""Every map point says which kind it is: recorded in the evidence, looked up by Loupe, or placed by a person
(cf-map, 13 Dec 2026). A looked-up pin is never presented as recorded, by the map API, the agent or the MCP."""
from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from services import map_point_kind as K
from services.neo4j.geo_service import GeoService


def _row(**over):
    row = {k: None for k in (
        "id", "key", "name", "type", "latitude", "longitude", "location_raw", "location_formatted",
        "geocoding_confidence", "geocoding_provider", "geocoding_query", "geocoding_formatted_address",
        "location_granularity", "coordinate_precision", "accuracy_meters", "manual_correction_history",
        "geocoding_status", "manual_fields", "geocoding_requested_by_name", "geocoding_requested_at",
        "geocoding_lookup_outcome", "geocoding_lookup_service", "geocoding_confirmed_by_name",
        "geocoding_confirmed_at", "geocoding_lookup_mode", "summary", "date", "source_files", "source_locations")}
    row.update(key="k1", name="Someone", type="Person", latitude=23.24, longitude=79.94, connections=[])
    row.update(over)
    return row


class _Session:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def run(self, query, **params):
        self.query = query
        return iter(self.rows)


def _locations(rows):
    with patch("services.neo4j.geo_service.driver.session", return_value=_Session(rows)):
        return GeoService().get_entities_with_locations(case_id="case-1")


class GraphPinKindTests(unittest.TestCase):
    def test_a_pin_from_a_model_reading_of_a_name_is_looked_up_with_its_words_and_file(self):
        # the Jabalpur kind of point: a nickname in a document, sent to the address service at ingestion, stamped
        # 'success' with no provider and no lookup mode. Before cf-map nothing said it was looked up.
        pin = _locations([_row(location_raw="NICKNAME", geocoding_status="success",
                               source_files=["production-1.pdf"],
                               source_locations=json.dumps([{"source_file": "production-1.pdf", "page": 4,
                                                             "source_document_id": "f-1"}]))])[0]
        self.assertEqual(pin["point_kind"], "looked_up")
        self.assertEqual(pin["point_kind_words"], "Looked up by Loupe")
        self.assertEqual(pin["looked_up_from"], {"words": "NICKNAME", "files_total": 1, "files": [
            {"name": "production-1.pdf", "page": 4, "evidence_file_id": "f-1"}]})

    def test_automatic_and_clicked_lookups_are_looked_up(self):
        pins = _locations([_row(key="a", geocoding_status="looked_up", geocoding_lookup_mode="auto"),
                           _row(key="b", geocoding_status="looked_up", geocoding_requested_by_name="A person")])
        self.assertEqual([p["point_kind"] for p in pins], ["looked_up", "looked_up"])

    def test_a_pin_a_person_moved_or_confirmed_is_placed_by_a_person(self):
        pins = _locations([_row(key="a", manual_fields=["latitude", "longitude", "location_raw"]),
                           _row(key="b", geocoding_status="looked_up", geocoding_confirmed_at="2026-12-01T10:00:00Z"),
                           _row(key="c", manual_fields=["summary"])])
        self.assertEqual([p["point_kind"] for p in pins], ["placed_by_person", "placed_by_person", "looked_up"])
        self.assertNotIn("looked_up_from", pins[0])

    def test_no_graph_pin_is_ever_called_recorded(self):
        for over in ({}, {"geocoding_status": "success"}, {"manual_fields": ["latitude"]},
                     {"geocoding_provider": "nominatim"}):
            self.assertNotEqual(_locations([_row(**over)])[0]["point_kind"], "recorded")

    def test_more_files_than_shown_are_counted(self):
        got = K.looked_up_from({"location_raw": "x"}, ["a.pdf", "b.pdf", "c.pdf", "d.pdf"], "not json")
        self.assertEqual((len(got["files"]), got["files_total"]), (3, 4))


class PhoneAndPhotoKindTests(unittest.TestCase):
    def test_phone_place_observations_the_phone_did_not_record_are_not_recorded(self):
        self.assertEqual(K.pol_kind("gps"), "recorded")
        self.assertEqual(K.pol_kind("wifi_position"), "recorded")
        self.assertEqual(K.pol_kind("media_exif"), "recorded")
        self.assertEqual(K.pol_kind("wifi_case_anchor"), "looked_up")
        self.assertEqual(K.pol_kind("cell"), "looked_up")
        self.assertEqual(K.pol_kind("person_placed"), "placed_by_person")

    def test_photo_places_are_recorded(self):
        from services import photo_data
        file = SimpleNamespace(id="f1", original_filename="IMG_1.jpg", metadata_={
            photo_data.PHOTO_KEY: {"gps": {"latitude": 1.0, "longitude": 2.0}}})
        with patch.object(photo_data, "_live_photos", return_value=[file]):
            pin = photo_data.photo_places(MagicMock(), "case-1")[0]
        self.assertEqual((pin["point_kind"], pin["point_kind_words"]), ("recorded", "Recorded in the evidence"))

    def test_the_agent_note_never_calls_a_lookup_recorded(self):
        note = K.graph_kind_note({"looked_up": 3, "placed_by_person": 1, "recorded": 0})
        self.assertIn("3 looked up by Loupe from written words, not recorded in the evidence", note)
        self.assertIn("1 placed or confirmed by a person", note)


class AgentMapToolTests(unittest.TestCase):
    def test_the_agent_map_tools_count_kinds_and_say_lookups_are_not_recorded(self):
        from services.agent.tools import AgentToolContext, make_agent_tools
        locations = [K.stamp({"key": "a", "latitude": 1.0, "longitude": 2.0}, "looked_up"),
                     K.stamp({"key": "b", "latitude": 1.0, "longitude": 2.0}, "looked_up"),
                     K.stamp({"key": "c", "latitude": 1.0, "longitude": 2.0}, "placed_by_person")]
        context = AgentToolContext(case_id="00000000-0000-0000-0000-0000000000aa")
        tools = {t.name: t for t in make_agent_tools(context)}
        with patch("services.agent.tools.geo_service.get_entities_with_locations", return_value=locations):
            listed = tools["get_map_locations"].invoke({})
            built = tools["build_map_artifact"].invoke({})
        self.assertEqual(listed["data"]["by_point_kind"], {"recorded": 0, "looked_up": 2, "placed_by_person": 1})
        self.assertIn("2 looked up by Loupe from written words, not recorded in the evidence", listed["summary"])
        self.assertEqual([p["point_kind"] for p in listed["data"]["locations"]],
                         ["looked_up", "looked_up", "placed_by_person"])
        self.assertEqual(built["data"]["by_point_kind"], {"recorded": 0, "looked_up": 2, "placed_by_person": 1})
        self.assertIn("not recorded in the evidence", built["summary"])


if __name__ == "__main__":
    unittest.main()
