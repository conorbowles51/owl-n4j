"""
Geo Service - location-related operations: geocoded entity retrieval,
location updates, location node creation, and relationship management.
"""

import json
import logging
from typing import Any, Dict, List, Optional

from services import map_point_kind
from services.neo4j.driver import driver

logger = logging.getLogger(__name__)


def _parse_list_property(value: Any) -> List[Dict[str, Any]]:
    """Neo4j stores structured history as JSON text; expose it as a list."""
    if not value:
        return []
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return []
        if isinstance(parsed, list):
            return [item for item in parsed if isinstance(item, dict)]
    return []


class GeoService:

    def get_entities_with_locations(
        self,
        entity_types: Optional[List[str]] = None,
        case_id: str = None,
        entity_keys: Optional[List[str]] = None,
    ) -> List[Dict]:
        """
        Get all entities that have geocoded locations.

        Args:
            entity_types: Optional filter for specific entity types
            case_id: REQUIRED - Filter to only include nodes belonging to this case

        Returns:
            List of entities with lat/lng coordinates
        """
        scoped_keys = None
        if entity_keys is not None:
            scoped_keys = list(dict.fromkeys(entity_keys))
            if not scoped_keys:
                return []

        with driver.session() as session:
            type_filter = ""
            scope_filter = ""
            connected_scope_filter = ""
            # case_id is always required
            params = {"case_id": case_id}

            if entity_types:
                type_filter = "AND labels(n)[0] IN $types"
                params["types"] = entity_types

            if scoped_keys is not None:
                params["entity_keys"] = scoped_keys
                scope_filter = "AND n.key IN $entity_keys"
                connected_scope_filter = "AND connected.key IN $entity_keys"

            # Always filter by case_id
            query = f"""
                MATCH (n)
                WHERE n.latitude IS NOT NULL
                  AND n.longitude IS NOT NULL
                  AND NONE(label IN labels(n) WHERE label IN ['Document', 'RecycleBin', 'RecycleBinItem'])
                  AND coalesce(n.system_node, false) <> true
                  {type_filter}
                  {scope_filter}
                  AND n.case_id = $case_id
                OPTIONAL MATCH (n)-[r]-(connected)
                WHERE connected IS NULL OR (
                  NONE(label IN labels(connected) WHERE label IN ['Document', 'RecycleBin', 'RecycleBinItem'])
                  AND coalesce(connected.system_node, false) <> true
                  AND connected.case_id = $case_id
                  {connected_scope_filter}
                )
                WITH n, collect(DISTINCT {{
                    key: connected.key,
                    name: connected.name,
                    type: labels(connected)[0],
                    relationship: type(r),
                    direction: CASE WHEN startNode(r) = n THEN 'outgoing' ELSE 'incoming' END
                }}) AS connections
                RETURN
                    n.id AS id,
                    n.key AS key,
                    n.name AS name,
                    labels(n)[0] AS type,
                    n.latitude AS latitude,
                    n.longitude AS longitude,
                    n.location_raw AS location_raw,
                    n.location_formatted AS location_formatted,
                    n.geocoding_confidence AS geocoding_confidence,
                    coalesce(n.geocoding_provider, n.geocode_source) AS geocoding_provider,
                    coalesce(n.geocoding_query, n.location_raw) AS geocoding_query,
                    coalesce(n.geocoding_formatted_address, n.location_formatted) AS geocoding_formatted_address,
                    coalesce(n.location_granularity, n.specificity, n.geocode_accuracy) AS location_granularity,
                    n.coordinate_precision AS coordinate_precision,
                    n.accuracy_meters AS accuracy_meters,
                    coalesce(n.manual_correction_history, n.geocoding_correction_history) AS manual_correction_history,
                    n.geocoding_status AS geocoding_status,
                    n.manual_fields AS manual_fields,
                    n.geocoding_requested_by_name AS geocoding_requested_by_name,
                    n.geocoding_requested_at AS geocoding_requested_at,
                    n.geocoding_lookup_outcome AS geocoding_lookup_outcome,
                    n.geocoding_lookup_service AS geocoding_lookup_service,
                    n.geocoding_confirmed_by_name AS geocoding_confirmed_by_name,
                    n.geocoding_confirmed_at AS geocoding_confirmed_at,
                    n.geocoding_lookup_mode AS geocoding_lookup_mode,
                    n.summary AS summary,
                    n.date AS date,
                    n.source_files AS source_files,
                    n.source_locations AS source_locations,
                    connections
            """

            result = session.run(query, **params)

            entities = []
            for record in result:
                entity = {
                    "id": record["id"],
                    "key": record["key"],
                    "name": record["name"],
                    "type": record["type"],
                    "latitude": record["latitude"],
                    "longitude": record["longitude"],
                    "location_raw": record["location_raw"],
                    "location_formatted": record["location_formatted"],
                    "geocoding_confidence": record["geocoding_confidence"],
                    "geocoding_provider": record["geocoding_provider"],
                    "geocoding_query": record["geocoding_query"],
                    "geocoding_formatted_address": record["geocoding_formatted_address"],
                    "location_granularity": record["location_granularity"],
                    "coordinate_precision": record["coordinate_precision"],
                    "accuracy_meters": record["accuracy_meters"],
                    "manual_correction_history": _parse_list_property(record["manual_correction_history"]),
                    "geocoding_status": record["geocoding_status"],
                    "manual_fields": record["manual_fields"] or [],
                    "geocoding_requested_by_name": record.get("geocoding_requested_by_name"),
                    "geocoding_requested_at": record.get("geocoding_requested_at"),
                    "geocoding_lookup_outcome": record.get("geocoding_lookup_outcome"),
                    "geocoding_lookup_service": record.get("geocoding_lookup_service"),
                    "geocoding_confirmed_by_name": record.get("geocoding_confirmed_by_name"),
                    "geocoding_confirmed_at": record.get("geocoding_confirmed_at"),
                    "geocoding_lookup_mode": record.get("geocoding_lookup_mode"),
                    "summary": record["summary"],
                    "date": record["date"],
                    "connections": [c for c in record["connections"] if c["key"]],
                }
                # Which kind of point this is (services.map_point_kind): never recorded, since the coordinates came
                # from looking up written words; placed by a person once a person confirmed or moved it.
                kind = map_point_kind.graph_pin_kind(entity)
                map_point_kind.stamp(entity, kind)
                if kind == map_point_kind.LOOKED_UP:
                    entity["looked_up_from"] = map_point_kind.looked_up_from(
                        entity, record.get("source_files"), record.get("source_locations"))
                entities.append(entity)

            return entities

    def get_locations_needing_review(
        self,
        case_id: str,
        entity_keys: Optional[List[str]] = None,
    ) -> List[Dict]:
        """
        Get entities flagged at ingestion that never received coordinates, so
        investigators can clear them from the map review queue.
        """
        scoped_keys = None
        if entity_keys is not None:
            scoped_keys = list(dict.fromkeys(entity_keys))
            if not scoped_keys:
                return []

        with driver.session() as session:
            scope_filter = ""
            params = {"case_id": case_id}
            if scoped_keys is not None:
                scope_filter = "AND n.key IN $entity_keys"
                params["entity_keys"] = scoped_keys

            query = f"""
                MATCH (n)
                WHERE n.case_id = $case_id
                  {scope_filter}
                  AND (n.latitude IS NULL OR n.longitude IS NULL)
                  AND n.geocoding_status IN ['ambiguous', 'unverified', 'failed', 'not_run']
                  AND NONE(
                    field IN coalesce(n.manual_fields, [])
                    WHERE field IN ['latitude', 'longitude', 'location_name', 'location_formatted']
                  )
                  AND NONE(label IN labels(n) WHERE label IN ['Document', 'RecycleBin', 'RecycleBinItem'])
                  AND coalesce(n.system_node, false) <> true
                RETURN
                    n.key AS key,
                    n.name AS name,
                    labels(n)[0] AS type,
                    n.location_raw AS location_raw,
                    n.geocoding_status AS geocoding_status,
                    n.geocoding_confidence AS geocoding_confidence,
                    n.manual_fields AS manual_fields,
                    n.geocoding_requested_by_name AS geocoding_requested_by_name,
                    n.geocoding_requested_at AS geocoding_requested_at,
                    n.geocoding_lookup_outcome AS geocoding_lookup_outcome,
                    n.geocoding_query AS geocoding_query,
                    n.geocoding_withdrawn_formatted_address AS geocoding_withdrawn_formatted_address
                ORDER BY n.name
            """
            result = session.run(query, **params)
            return [
                {
                    "key": record["key"],
                    "name": record["name"],
                    "type": record["type"],
                    "location_raw": record["location_raw"],
                    "geocoding_status": record["geocoding_status"],
                    "geocoding_confidence": record["geocoding_confidence"],
                    "manual_fields": record["manual_fields"] or [],
                    "geocoding_requested_by_name": record.get("geocoding_requested_by_name"),
                    "geocoding_requested_at": record.get("geocoding_requested_at"),
                    "geocoding_lookup_outcome": record.get("geocoding_lookup_outcome"),
                    "geocoding_query": record.get("geocoding_query"),
                    "geocoding_withdrawn_formatted_address": record.get("geocoding_withdrawn_formatted_address"),
                }
                for record in result
            ]

    def update_entity_location(self, node_key: str, case_id: str, location_name: str, latitude: float, longitude: float) -> Dict:
        """Update the location properties of an entity node."""
        with driver.session() as session:
            result = session.run(
                """
                MATCH (n {key: $key, case_id: $case_id})
                SET n.location_name = $location_name,
                    n.location_formatted = $location_name,
                    n.latitude = $latitude,
                    n.longitude = $longitude
                RETURN n.key AS key, n.name AS name, labels(n)[0] AS type
                """,
                key=node_key,
                case_id=case_id,
                location_name=location_name,
                latitude=latitude,
                longitude=longitude,
            )
            record = result.single()
            if not record:
                raise ValueError(f"Node not found: {node_key} in case {case_id}")
            return {
                "success": True,
                "node": {"key": record["key"], "name": record["name"], "type": record["type"]},
                "location": {"location_name": location_name, "latitude": latitude, "longitude": longitude},
            }

    def remove_entity_location(self, node_key: str, case_id: str) -> Dict:
        """Remove location properties from an entity node (node stays in graph)."""
        with driver.session() as session:
            result = session.run(
                """
                MATCH (n {key: $key, case_id: $case_id})
                REMOVE n.latitude, n.longitude, n.location_name, n.location_formatted,
                       n.location_raw, n.geocoding_confidence
                RETURN n.key AS key, n.name AS name, labels(n)[0] AS type
                """,
                key=node_key,
                case_id=case_id,
            )
            record = result.single()
            if not record:
                raise ValueError(f"Node not found: {node_key} in case {case_id}")
            return {
                "success": True,
                "node": {"key": record["key"], "name": record["name"], "type": record["type"]},
            }

    def get_all_nodes(self, case_id: str) -> List[Dict]:
        """Return every non-Document node for a case with key properties."""
        with driver.session() as session:
            result = session.run(
                """
                MATCH (n {case_id: $case_id})
                WHERE NOT n:Document
                RETURN n.key AS key, n.name AS name, labels(n)[0] AS type,
                       n.latitude AS latitude, n.longitude AS longitude,
                       n.location_raw AS location_raw
                """,
                case_id=case_id,
            )
            return [dict(r) for r in result]

    def update_entity_location_full(
        self,
        node_key: str,
        case_id: str,
        location_raw: str,
        latitude: float,
        longitude: float,
        location_formatted: str,
        geocoding_confidence: str,
        location_granularity: Optional[str] = None,
    ) -> Dict:
        """Set all location properties on an entity node."""
        with driver.session() as session:
            result = session.run(
                """
                MATCH (n {key: $key, case_id: $case_id})
                SET n.location_raw = $location_raw,
                    n.latitude = $latitude,
                    n.longitude = $longitude,
                    n.location_formatted = $location_formatted,
                    n.location_name = $location_formatted,
                    n.geocoding_status = 'success',
                    n.geocoding_confidence = $geocoding_confidence,
                    n.geocoding_provider = 'nominatim',
                    n.geocoding_query = $location_raw,
                    n.geocoding_formatted_address = $location_formatted,
                    n.location_granularity = $location_granularity
                RETURN n.key AS key, n.name AS name, labels(n)[0] AS type
                """,
                key=node_key,
                case_id=case_id,
                location_raw=location_raw,
                latitude=latitude,
                longitude=longitude,
                location_formatted=location_formatted,
                geocoding_confidence=geocoding_confidence,
                location_granularity=location_granularity,
            )
            record = result.single()
            return dict(record) if record else {}

    def create_location_node(
        self,
        case_id: str,
        name: str,
        latitude: float,
        longitude: float,
        location_formatted: str,
        geocoding_confidence: str,
        location_granularity: Optional[str] = None,
        context: str = "",
    ) -> Optional[str]:
        """Create a new Location node in the graph and return its key."""
        import uuid
        node_key = f"loc_{uuid.uuid4().hex[:12]}"
        with driver.session() as session:
            result = session.run(
                """
                CREATE (n:Location {
                    key: $key,
                    name: $name,
                    case_id: $case_id,
                    latitude: $latitude,
                    longitude: $longitude,
                    location_raw: $name,
                    location_formatted: $location_formatted,
                    location_name: $location_formatted,
                    geocoding_status: 'success',
                    geocoding_confidence: $geocoding_confidence,
                    geocoding_provider: 'nominatim',
                    geocoding_query: $name,
                    geocoding_formatted_address: $location_formatted,
                    location_granularity: $location_granularity,
                    summary: $context,
                    source: 'geo_rescan'
                })
                RETURN n.key AS key
                """,
                key=node_key,
                name=name,
                case_id=case_id,
                latitude=latitude,
                longitude=longitude,
                location_formatted=location_formatted,
                geocoding_confidence=geocoding_confidence,
                location_granularity=location_granularity,
                context=context,
            )
            record = result.single()
            return record["key"] if record else None

    def ensure_located_at_relationship(
        self,
        source_key: str,
        target_key: str,
        case_id: str,
        context: str = "",
    ) -> bool:
        """Create a LOCATED_AT relationship if it doesn't exist. Returns True if created."""
        with driver.session() as session:
            result = session.run(
                """
                MATCH (a {key: $source_key, case_id: $case_id})
                MATCH (b {key: $target_key, case_id: $case_id})
                WHERE NOT (a)-[:LOCATED_AT]->(b)
                CREATE (a)-[r:LOCATED_AT {context: $context, source: 'geo_rescan'}]->(b)
                RETURN type(r) AS rel_type
                """,
                source_key=source_key,
                target_key=target_key,
                case_id=case_id,
                context=context,
            )
            return result.single() is not None


geo_service = GeoService()
