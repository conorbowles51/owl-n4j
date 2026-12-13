import pytest

from app.pipeline import write_graph
from app.pipeline.resolve_entities import ResolvedEntity
from app.services.geocoding import GeocodeRequest, GeocodeResult


@pytest.fixture(autouse=True)
def automatic_address_lookup(monkeypatch):
    """The tests below place a stored answer as a case in automatic address lookup does; the 'flag' tests at the end
    of this file turn it off."""
    async def automatic(case_id):
        return True
    monkeypatch.setattr(write_graph, "case_places_addresses_on_its_own", automatic)


@pytest.mark.asyncio
async def test_write_entities_preserves_manual_fields(monkeypatch):
    captured = {}

    async def fake_apply_geocoding(entities, case_id=None):
        return None

    async def fake_execute_write(query, params):
        captured["query"] = query
        captured["params"] = params

    monkeypatch.setattr(write_graph, "_apply_geocoding", fake_apply_geocoding)
    monkeypatch.setattr(write_graph.neo4j_client, "execute_write", fake_execute_write)

    entity = ResolvedEntity(
        id="event-1",
        category="Event",
        specific_type="Incident",
        name="Warehouse incident",
        properties={"date": "2024-01-01", "description": "AI description"},
        summary="AI summary",
    )

    await write_graph._write_entities([entity], case_id="case-1", job_id="job-1")

    assert "coalesce(n.manual_fields, []) AS manual_fields" in captured["query"]
    assert "apoc.map.removeKeys(node, manual_fields + ['_transcript_binding'])" in captured["query"]
    assert "WHEN 'summary' IN manual_fields THEN prev_summary" in captured["query"]
    assert "WHEN NOT 'category' IN manual_fields" in captured["query"]
    assert captured["params"]["nodes"][0]["date"] == "2024-01-01"


@pytest.mark.asyncio
async def test_write_entities_canonicalizes_temporal_aliases_and_preserves_lists(monkeypatch):
    captured = {}

    async def fake_apply_geocoding(entities, case_id=None):
        return None

    async def fake_execute_write(query, params):
        captured["query"] = query
        captured["params"] = params

    monkeypatch.setattr(write_graph, "_apply_geocoding", fake_apply_geocoding)
    monkeypatch.setattr(write_graph.neo4j_client, "execute_write", fake_execute_write)

    entity = ResolvedEntity(
        id="comm-1",
        category="Communication",
        specific_type="Phone Call",
        name="Jail call",
        properties={
            "timestamp": "2025-04-12 06:21:47-06:23:45",
            "participants": ["Timothy Valentin", "Unknown recipient"],
        },
        summary="A jail call.",
    )

    await write_graph._write_entities([entity], case_id="case-1", job_id="job-1")

    node = captured["params"]["nodes"][0]
    assert node["date"] == "2025-04-12"
    assert node["time"] == "06:21"
    assert node["end_time"] == "06:23"
    assert node["participants"] == ["Timothy Valentin", "Unknown recipient"]


@pytest.mark.asyncio
async def test_apply_geocoding_attempts_and_retains_vague_locations(monkeypatch):
    monkeypatch.setattr(write_graph, "GEOCODABLE_CATEGORIES", {"Communication"})
    queries = []

    async def fake_geocode(request):
        queries.append(request.query)
        return GeocodeResult(
            provider="nominatim",
            normalized_query=request.query,
            original_query=request.query,
            status="failed",
        )

    monkeypatch.setattr(write_graph.geocoding_service, "geocode", fake_geocode)

    entity = ResolvedEntity(
        id="comm-1",
        category="Communication",
        specific_type="Message",
        name="Message mentioning location",
        properties={"location_raw": "overseas"},
        summary="A message mentioning a vague location.",
    )

    await write_graph._apply_geocoding([entity])

    assert queries == ["overseas"]
    assert entity.properties["location_raw"] == "overseas"
    assert entity.properties["location_specificity"] == "unknown"
    assert entity.properties["geocoding_status"] == "failed"
    assert "latitude" not in entity.properties
    assert "longitude" not in entity.properties


@pytest.mark.asyncio
async def test_apply_geocoding_replaces_coarse_pin_after_successful_specificity_upgrade(
    monkeypatch,
):
    monkeypatch.setattr(write_graph, "GEOCODABLE_CATEGORIES", {"Location"})

    async def fake_geocode(request):
        assert request.query == "12 Fleet Street, London, United Kingdom"
        return GeocodeResult(
            provider="nominatim",
            normalized_query=request.query.lower(),
            original_query=request.query,
            status="success",
            latitude=51.513,
            longitude=-0.111,
            formatted_address="12 Fleet Street, London, United Kingdom",
            confidence="high",
        )

    monkeypatch.setattr(write_graph.geocoding_service, "geocode", fake_geocode)
    entity = ResolvedEntity(
        id="loc-1",
        category="Location",
        specific_type="Address",
        name="Fleet Street location",
        properties={
            "address": "12 Fleet Street",
            "city": "London",
            "country": "United Kingdom",
            "location_specificity": "exact_address",
            "latitude": 54.0,
            "longitude": -2.0,
            "_force_regeocode": True,
            "_previous_geocoding_state": {
                "location_raw": "United Kingdom",
                "location_specificity": "country",
                "latitude": 54.0,
                "longitude": -2.0,
                "geocoding_status": "success",
            },
        },
    )

    await write_graph._apply_geocoding([entity])

    assert entity.properties["latitude"] == 51.513
    assert entity.properties["longitude"] == -0.111
    assert entity.properties["location_specificity"] == "exact_address"
    assert entity.properties["geocoding_status"] == "success"


@pytest.mark.asyncio
async def test_apply_geocoding_keeps_coarse_pin_when_specificity_upgrade_fails(
    monkeypatch,
):
    monkeypatch.setattr(write_graph, "GEOCODABLE_CATEGORIES", {"Location"})

    async def fake_geocode(request):
        return GeocodeResult(
            provider="nominatim",
            normalized_query=request.query.lower(),
            original_query=request.query,
            status="failed",
        )

    monkeypatch.setattr(write_graph.geocoding_service, "geocode", fake_geocode)
    entity = ResolvedEntity(
        id="loc-1",
        category="Location",
        specific_type="Address",
        name="Fleet Street location",
        properties={
            "address": "12 Fleet Street",
            "city": "London",
            "location_specificity": "exact_address",
            "latitude": 54.0,
            "longitude": -2.0,
            "_force_regeocode": True,
            "_previous_geocoding_state": {
                "location_raw": "United Kingdom",
                "location_specificity": "country",
                "latitude": 54.0,
                "longitude": -2.0,
                "geocoding_status": "success",
                "geocoding_confidence": "high",
            },
        },
    )

    await write_graph._apply_geocoding([entity])

    assert entity.properties["latitude"] == 54.0
    assert entity.properties["longitude"] == -2.0
    assert entity.properties["location_specificity"] == "country"
    assert entity.properties["geocoding_status"] == "success"
    assert entity.properties["geocoding_confidence"] == "high"


@pytest.mark.asyncio
async def test_write_entities_persists_location_and_geocoder_signals_separately(
    monkeypatch,
):
    captured = {}

    async def fake_geocode(request):
        assert request.query == "Ireland"
        return GeocodeResult(
            provider="nominatim",
            normalized_query="ireland",
            original_query="Ireland",
            status="success",
            latitude=53.4,
            longitude=-8.0,
            formatted_address="Ireland",
            confidence="high",
        )

    async def fake_execute_write(query, params):
        captured["params"] = params

    monkeypatch.setattr(write_graph.geocoding_service, "geocode", fake_geocode)
    monkeypatch.setattr(write_graph.neo4j_client, "execute_write", fake_execute_write)
    entity = ResolvedEntity(
        id="ireland-1",
        category="Location",
        specific_type="Country",
        name="Ireland",
        properties={
            "location_raw": "Ireland",
            "country": "Ireland",
            "location_specificity": "country",
        },
        confidence=0.2,
    )

    await write_graph._write_entities([entity], case_id="case-1", job_id="job-1")

    node = captured["params"]["nodes"][0]
    assert node["confidence"] == 0.2
    assert node["location_specificity"] == "country"
    assert node["geocoding_confidence"] == "high"
    assert node["geocoding_status"] == "success"


@pytest.mark.asyncio
async def test_apply_geocoding_passes_structured_request_and_stores_provider_importance(
    monkeypatch,
):
    monkeypatch.setattr(write_graph, "GEOCODABLE_CATEGORIES", {"Person"})
    captured: list[GeocodeRequest] = []

    async def fake_geocode(request):
        captured.append(request)
        return GeocodeResult(
            provider="nominatim",
            normalized_query="match-v2|45 fleet street",
            original_query=request.query,
            status="success",
            latitude=51.5,
            longitude=-0.1,
            formatted_address="45 Fleet Street, London, EC4Y 1AA, United Kingdom",
            confidence="high",
            provider_importance=0.02,
        )

    monkeypatch.setattr(write_graph.geocoding_service, "geocode", fake_geocode)
    entity = ResolvedEntity(
        id="person-1",
        category="Person",
        specific_type="Individual",
        name="Alex Example",
        properties={
            "address": "45 Fleet Street, EC4Y 1AA",
            "city": "London",
            "country": "United Kingdom",
            "location_specificity": "exact_address",
        },
    )

    await write_graph._apply_geocoding([entity])

    assert len(captured) == 1
    assert isinstance(captured[0], GeocodeRequest)
    assert captured[0].address == "45 Fleet Street, EC4Y 1AA"
    assert entity.properties["geocoding_provider_importance"] == 0.02


def _stored_answer(lat=23.24, lon=79.94):
    async def fake_geocode(request):
        return GeocodeResult(provider="nominatim", normalized_query=request.query.lower(),
                             original_query=request.query, status="success", latitude=lat, longitude=lon,
                             formatted_address="A village far away", confidence="high")
    return fake_geocode


@pytest.mark.asyncio
async def test_a_flag_case_is_not_placed_from_a_stored_answer_and_waits_for_a_click(monkeypatch):
    # cf-map, 13 Dec 2026: a nickname read as a place matched a far-off village from the stored answers. In a case
    # whose lookup waits for a person, ingestion places nothing: the address waits in Needs review.
    monkeypatch.setattr(write_graph, "GEOCODABLE_CATEGORIES", {"Person"})
    async def flag(case_id):
        assert case_id == "case-1"
        return False
    monkeypatch.setattr(write_graph, "case_places_addresses_on_its_own", flag)
    monkeypatch.setattr(write_graph.geocoding_service, "geocode", _stored_answer())
    entity = ResolvedEntity(id="p-1", category="Person", specific_type="Individual", name="Someone",
                            properties={"location_raw": "NICKNAME"})

    await write_graph._apply_geocoding([entity], "case-1")

    assert "latitude" not in entity.properties and "longitude" not in entity.properties
    assert entity.properties["geocoding_status"] == "not_run"
    assert entity.properties["location_raw"] == "NICKNAME"


@pytest.mark.asyncio
async def test_a_flag_case_keeps_an_existing_pin_when_a_finer_answer_is_stored(monkeypatch):
    monkeypatch.setattr(write_graph, "GEOCODABLE_CATEGORIES", {"Location"})
    async def flag(case_id):
        return False
    monkeypatch.setattr(write_graph, "case_places_addresses_on_its_own", flag)
    monkeypatch.setattr(write_graph.geocoding_service, "geocode", _stored_answer(51.5, -0.1))
    before = {"location_raw": "United Kingdom", "latitude": 54.0, "longitude": -2.0, "geocoding_status": "success"}
    entity = ResolvedEntity(id="loc-1", category="Location", specific_type="Address", name="Somewhere",
                            properties={"address": "12 Fleet Street", "city": "London", "latitude": 54.0,
                                        "longitude": -2.0, "_force_regeocode": True,
                                        "_previous_geocoding_state": dict(before)})

    await write_graph._apply_geocoding([entity], "case-1")

    assert entity.properties["latitude"] == 54.0 and entity.properties["longitude"] == -2.0
    assert entity.properties["geocoding_status"] == "success"


def test_the_default_waits_for_a_click_unless_the_server_says_auto(monkeypatch):
    monkeypatch.delenv("ADDRESS_LOOKUP_DEFAULT", raising=False)
    assert write_graph.address_lookup_default() == "flag"
    monkeypatch.setenv("ADDRESS_LOOKUP_DEFAULT", "auto")
    assert write_graph.address_lookup_default() == "auto"

