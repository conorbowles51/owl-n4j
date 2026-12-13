"""Which kind each map point is: recorded in the evidence, looked up by Loupe, or placed by a person.

Every API that returns map points stamps each point with ``point_kind`` and ``point_kind_words`` from here, so the
map, the chat agent and the MCP tools never present a looked-up place as recorded (cf-map, 13 Dec 2026).

- ``recorded``: the device or file holds the coordinates itself. A phone report's Coordinate (``pv_location_point``),
  a photo's own GPS data, and the phone places built from them.
- ``looked_up``: Loupe placed it from words, a name or a model's reading. Every graph entity pin starts here: its
  coordinates come from sending a written place (``location_raw``) to an address service, at ingestion, by the
  automatic lookup, by a person's click on Look up, or from the document rescan's model reading. Also a WiFi network
  given the position of the same phone's GPS fixes, and a cell tower placed from a reference list: the phone did
  not record those positions.
- ``placed_by_person``: a person on the case confirmed the pin or put it where it is (``manual_fields`` holds the
  coordinates, or ``geocoding_confirmed_at`` is set), or placed a written place or a payment on the map.
"""
from __future__ import annotations

import json
from typing import Any

RECORDED = "recorded"
LOOKED_UP = "looked_up"
PLACED_BY_PERSON = "placed_by_person"
KINDS = (RECORDED, LOOKED_UP, PLACED_BY_PERSON)
WORDS = {
    RECORDED: "Recorded in the evidence",
    LOOKED_UP: "Looked up by Loupe",
    PLACED_BY_PERSON: "Placed by a person",
}
EXPLAIN = {
    RECORDED: "The phone or file holds these coordinates itself.",
    LOOKED_UP: "Loupe placed this from words, a name or other records. The evidence holds no coordinates for it, "
               "so it may be the wrong place.",
    PLACED_BY_PERSON: "A person on the case placed or confirmed this point.",
}

# Phone place observations (pattern of life) whose position the phone did not record.
POL_LOOKED_UP = frozenset({"wifi_case_anchor", "cell"})
POL_PLACED_BY_PERSON = frozenset({"person_placed"})
_PERSON_FIELDS = frozenset({"latitude", "longitude"})


def graph_pin_kind(entity: dict[str, Any]) -> str:
    """A graph entity's pin: placed by a person when a person confirmed it or set its coordinates, else looked up."""
    manual = entity.get("manual_fields") or []
    if isinstance(manual, str):
        manual = [manual]
    if entity.get("geocoding_confirmed_at") or _PERSON_FIELDS & set(manual):
        return PLACED_BY_PERSON
    return LOOKED_UP


def pol_kind(source_kind: str | None) -> str:
    """A phone place observation by its source kind."""
    if source_kind in POL_PLACED_BY_PERSON:
        return PLACED_BY_PERSON
    if source_kind in POL_LOOKED_UP:
        return LOOKED_UP
    return RECORDED


def stamp(point: dict[str, Any], kind: str) -> dict[str, Any]:
    """Adds the kind and its words to a point (in place) and returns it."""
    point["point_kind"] = kind
    point["point_kind_words"] = WORDS[kind]
    return point


def _locations(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [v for v in value or [] if isinstance(v, dict)] if isinstance(value, list) else []


def looked_up_from(entity: dict[str, Any], source_files: Any = None, source_locations: Any = None,
                   most: int = 3) -> dict[str, Any]:
    """What words a looked-up pin was placed from and where they are: the written place and up to ``most`` files
    (name, page when known, evidence file id when known), with how many files there are in all."""
    words = entity.get("location_raw") or entity.get("geocoding_query") or None
    files: list[dict[str, Any]] = []
    seen: set[str] = set()
    for loc in _locations(source_locations):
        name = str(loc.get("source_file") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        page = loc.get("page") if loc.get("page") is not None else loc.get("page_number")
        files.append({"name": name, "page": page if isinstance(page, int) else None,
                      "evidence_file_id": str(loc["source_document_id"]) if loc.get("source_document_id") else None})
    for name in source_files or []:
        name = str(name or "").strip()
        if name and name not in seen:
            seen.add(name)
            files.append({"name": name, "page": None, "evidence_file_id": None})
    return {"words": words, "files": files[:most], "files_total": len(files)}


def counts(points: list[dict[str, Any]]) -> dict[str, int]:
    """How many points of each kind, every kind listed."""
    out = {k: 0 for k in KINDS}
    for p in points:
        k = p.get("point_kind")
        if k in out:
            out[k] += 1
    return out


def graph_kind_note(by_kind: dict[str, int]) -> str:
    """One sentence for a list of graph entity pins: how many were looked up and how many a person placed."""
    looked, placed = by_kind.get(LOOKED_UP, 0), by_kind.get(PLACED_BY_PERSON, 0)
    if not looked and not placed:
        return "No looked-up or person-placed places."
    parts = []
    if looked:
        parts.append("%s looked up by Loupe from written words, not recorded in the evidence, so each may be the "
                     "wrong place" % "{:,}".format(looked))
    if placed:
        parts.append("%s placed or confirmed by a person" % "{:,}".format(placed))
    return "Of these places, " + "; ".join(parts) + "."

