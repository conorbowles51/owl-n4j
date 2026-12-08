"""Unit tests for MCP movement summary and date-filtered phone contact helpers."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from services.mcp import movement_tools


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class _FakeConn:
    def __init__(self, pol_rows, raw_rows=None):
        self._pol_rows = pol_rows
        self._raw_rows = raw_rows or []
        self.queries: list[str] = []

    def execute(self, stmt, params=None):
        sql = str(stmt)
        self.queries.append(sql)
        if "FROM pol_place_observation" in sql:
            return _FakeResult(self._pol_rows)
        if "FROM pv_location_point" in sql:
            return _FakeResult(self._raw_rows)
        return _FakeResult([])


def test_phone_movement_summary_clusters_year_observations_and_filters_null_island(monkeypatch):
    from services.agent import phone_cross_tools as pct
    from services.pattern_of_life import places as pol_places
    from services.phone import map as phone_map

    monkeypatch.setattr(
        movement_tools,
        "_resolve_extraction_ids",
        lambda conn, cid, person=None, phone=None: (
            ["11111111-1111-1111-1111-111111111111"],
            {"person": "John Kennedy", "phones": ["Phone 1"]},
        ),
    )
    monkeypatch.setattr(pct, "_zone", lambda conn, cid, exts, zone: (ZoneInfo("America/New_York"), "America/New_York"))
    monkeypatch.setattr(pol_places, "undated_positions", lambda conn, exts: 7)
    monkeypatch.setattr(
        phone_map,
        "summary",
        lambda conn, cid, f: {"total": 10, "positioned": 3, "not_positionable": [{"reason": "no coords", "count": 7}]},
    )
    monkeypatch.setattr(
        movement_tools,
        "_try_reverse_geocode",
        lambda lat, lon: "Washington, DC, US" if round(lat, 1) == 38.9 else "New York, NY, US",
    )

    pol_rows = [
        # Null island (0, 0) must be skipped
        SimpleNamespace(
            record_uid="rec-zero",
            extraction_id="11111111-1111-1111-1111-111111111111",
            kind="presence",
            source_kind="gps",
            lat=0.0,
            lon=0.0,
            radius_m=5.0,
            instant=datetime(2022, 1, 10, 12, 0, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            record_uid="rec-dc-1",
            extraction_id="11111111-1111-1111-1111-111111111111",
            kind="presence",
            source_kind="gps",
            lat=38.9072,
            lon=-77.0369,
            radius_m=15.0,
            instant=datetime(2022, 3, 14, 15, 0, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            record_uid="rec-dc-2",
            extraction_id="11111111-1111-1111-1111-111111111111",
            kind="presence",
            source_kind="wifi",
            lat=38.9081,
            lon=-77.0371,
            radius_m=40.0,
            instant=datetime(2022, 3, 14, 18, 0, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            record_uid="rec-nyc-1",
            extraction_id="11111111-1111-1111-1111-111111111111",
            kind="presence",
            source_kind="gps",
            lat=40.7128,
            lon=-74.0060,
            radius_m=12.0,
            instant=datetime(2022, 7, 4, 20, 0, tzinfo=timezone.utc),
        ),
    ]
    conn = _FakeConn(pol_rows=pol_rows)

    res = movement_tools.phone_movement_summary(
        conn,
        "22222222-2222-2222-2222-222222222222",
        person="John Kennedy",
        start="2022-01-01",
        end="2022-12-31",
    )
    assert res["available"] is True
    assert res["source_table"] == "pol_place_observation"
    assert res["total_observations"] == 3  # (0,0) dropped
    assert res["days_with_observations"] == 2
    assert res["distinct_clusters_total"] == 2
    assert res["undated_positions"] == 7
    assert res["top_clusters"][0]["place_label"] == "Washington, DC, US"
    assert res["top_clusters"][0]["observations"] == 2
    assert res["top_clusters"][0]["sample_rec"] == "rec://rec-dc-1"
    assert [d["date"] for d in res["days"]] == ["2022-03-14", "2022-07-04"]
    assert "not proof of who carried it" in res["caveat"]


def test_phone_movement_summary_falls_back_to_pv_location_point_and_validates_dates(monkeypatch):
    from services.agent import phone_cross_tools as pct
    from services.pattern_of_life import places as pol_places
    from services.phone import map as phone_map

    monkeypatch.setattr(
        movement_tools,
        "_resolve_extraction_ids",
        lambda conn, cid, person=None, phone=None: (["11111111-1111-1111-1111-111111111111"], {"phone": "C1"}),
    )
    monkeypatch.setattr(pct, "_zone", lambda conn, cid, exts, zone: (timezone.utc, "UTC"))
    monkeypatch.setattr(pol_places, "undated_positions", lambda conn, exts: 0)
    monkeypatch.setattr(phone_map, "summary", lambda conn, cid, f: {"total": 1, "positioned": 1, "not_positionable": []})
    monkeypatch.setattr(movement_tools, "_try_reverse_geocode", lambda lat, lon: None)

    raw_rows = [
        SimpleNamespace(
            record_uid="rec-raw-1",
            extraction_id="11111111-1111-1111-1111-111111111111",
            kind="Location",
            source_kind="gps",
            lat=53.3498,
            lon=-6.2603,
            radius_m=20.0,
            instant=datetime(2022, 6, 1, 9, 0, tzinfo=timezone.utc),
        ),
    ]
    conn = _FakeConn(pol_rows=[], raw_rows=raw_rows)
    res = movement_tools.phone_movement_summary(conn, "22222222-2222-2222-2222-222222222222", phone="C1")
    assert res["source_table"] == "pv_location_point"
    assert res["total_observations"] == 1
    assert res["days"][0]["date"] == "2022-06-01"

    with pytest.raises(ValueError):
        movement_tools.phone_movement_summary(
            conn,
            "22222222-2222-2222-2222-222222222222",
            phone="C1",
            start="2022-12-31",
            end="2022-01-01",
        )


def test_phone_contacts_in_period_validation():
    conn = _FakeConn([])
    with pytest.raises(ValueError):
        movement_tools.phone_contacts_in_period(conn, "22222222-2222-2222-2222-222222222222")
    with pytest.raises(ValueError):
        movement_tools.phone_contacts_in_period(
            conn,
            "22222222-2222-2222-2222-222222222222",
            person="John Kennedy",
            start="2022-12-31",
            end="2022-01-01",
        )
