"""MCP tools for Neo4j graph exploration, chronological timeline events, and geocoded map locations."""
from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from services.mcp.bridge import invoke_agent_read_tool


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def search_graph_entities(
        case_id: str,
        query: str,
        limit: int = 20,
        offset: int = 0,
        exact: bool = False,
    ) -> dict[str, Any]:
        """Search Neo4j graph entities by person/org/place name, alias, initials, key, or meaning.

        Use this to locate exact `entity_key` values before calling `get_entity_details`,
        `get_entity_neighborhood`, or `find_paths_between_entities`. With `exact=False` (default),
        uses hybrid embeddings + name expansion (falls back cleanly to word search if embeddings are
        unavailable). Pass `exact=True` for fast Neo4j-only literal matching with zero LLM/embedding calls.
        """
        return invoke_agent_read_tool(
            case_id,
            "search_graph_entities",
            {"query": query, "limit": limit, "offset": offset, "exact": exact},
        )

    @mcp.tool()
    def inspect_graph_schema(
        case_id: str,
        labels: list[str] | None = None,
        relationship_types: list[str] | None = None,
        sample_limit: int = 5,
    ) -> dict[str, Any]:
        """Inspect the actual Neo4j node labels, relationship types, property names, and sample values in this case.

        Call this before writing a custom query with `run_readonly_cypher` so you use the real
        labels, relationship names, and property keys present in the case graph rather than guessing.
        """
        return invoke_agent_read_tool(
            case_id,
            "inspect_graph_schema",
            {
                "labels": labels,
                "relationship_types": relationship_types,
                "sample_limit": sample_limit,
            },
        )

    @mcp.tool()
    def get_entity_details(case_id: str, entity_key: str) -> dict[str, Any]:
        """Load full properties, aliases, notes, and immediate relationships for one Neo4j entity by exact `entity_key`.

        Obtain `entity_key` from `search_graph_entities` or `get_case_overview` first. Use
        `get_entity_neighborhood` if you need 2-3 hops around the entity.
        """
        return invoke_agent_read_tool(case_id, "get_entity_details", {"entity_key": entity_key})

    @mcp.tool()
    def get_entity_neighborhood(
        case_id: str,
        entity_key: str,
        depth: int = 1,
        relationship_types: list[str] | None = None,
    ) -> dict[str, Any]:
        """Expand the Neo4j graph around an exact `entity_key` up to 1-3 hops, optionally filtered by relationship types.

        Use this to map a subject's connected people, companies, properties, locations, documents,
        and events. Keep `depth=1` or `2` on dense entities before trying `depth=3`.
        """
        result = invoke_agent_read_tool(
            case_id,
            "get_entity_neighborhood",
            {"entity_key": entity_key, "depth": max(1, min(int(depth), 3))},
        )
        wanted = {t.strip().upper() for t in (relationship_types or []) if t and t.strip()}
        if wanted and result.get("status") != "error" and isinstance(result.get("data"), dict):
            data = result["data"]
            links = data.get("links") or []
            kept = [lnk for lnk in links if str(lnk.get("type") or "").upper() in wanted]
            ends = {entity_key} | {str(lnk.get(e)) for lnk in kept for e in ("source", "target")}
            data["links"] = kept
            data["nodes"] = [n for n in (data.get("nodes") or []) if str(n.get("key")) in ends]
            data["links_of_other_types"] = len(links) - len(kept)
            data["filtered_relationship_types"] = sorted(wanted)
        return result

    @mcp.tool()
    def find_paths_between_entities(
        case_id: str,
        source_key: str,
        target_key: str,
        max_depth: int = 4,
    ) -> dict[str, Any]:
        """Find shortest paths (1-6 hops) between two Neo4j entities in the case graph, excluding `source_files` edges.

        Use this to uncover indirect links between a subject and another person, company, address,
        or event. Both `source_key` and `target_key` must be exact entity keys from `search_graph_entities`.
        """
        return invoke_agent_read_tool(
            case_id,
            "find_paths_between_entities",
            {
                "source_key": source_key,
                "target_key": target_key,
                "max_depth": max(1, min(int(max_depth), 6)),
            },
        )

    @mcp.tool()
    def run_readonly_cypher(
        case_id: str,
        query: str,
        params: dict[str, Any] | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Run a bounded, read-only Cypher query against the case's Neo4j graph (auto-scoped to `$case_id`, 30s timeout).

        Call `inspect_graph_schema` first so labels and properties match the case. Do NOT use this to
        sum financial amounts (`TRANSFERRED_TO` / `FinancialTransaction`) — graph money is navigation
        only; use `analyze_financial_transactions` or `get_money_between` for authoritative totals.
        """
        return invoke_agent_read_tool(
            case_id,
            "run_readonly_cypher",
            {"query": query, "params": params or {}, "limit": limit},
        )

    @mcp.tool()
    def get_timeline_events(
        case_id: str,
        people: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        event_types: list[str] | None = None,
        text: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        additions_offset: int = 0,
    ) -> dict[str, Any]:
        """Read chronological Neo4j timeline events AND investigator Timeline additions, filterable by people and dates.

        Ideal for reconstructing a subject's dated actions/movements from discovery documents (e.g.
        `people=['John Kennedy'], start_date='2022-01-01', end_date='2022-12-31'`). Phone messages
        and calls are NOT included here — check `phone_messages` and `get_activity_timeline` as well.
        Pass `cursor` / `additions_offset` from the previous response to paginate.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_timeline_events",
            {
                "people": people,
                "start_date": start_date,
                "end_date": end_date,
                "event_types": event_types,
                "text": text,
                "limit": limit,
                "cursor": cursor,
                "additions_offset": additions_offset,
            },
        )

    @mcp.tool()
    def get_map_locations(
        case_id: str,
        entity_types: list[str] | None = None,
        entity_keys: list[str] | None = None,
        place: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """List geocoded graph entities (addresses, properties, cities, travel sites) with full `places_by_country` counts.

        Each place has `point_kind`: `looked_up` (Loupe placed it from written words; the evidence holds no
        coordinates, so it may be the wrong place) or `placed_by_person`. None of these is a recorded position.

        Use `place` (e.g. `'London'`, `'Spain'`, `'New York'`) or `entity_keys` to filter. Phone GPS
        and cell-tower location points are stored separately — call `get_phone_movement_summary` or
        `phone_places` for device locations.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_map_locations",
            {
                "entity_types": entity_types,
                "entity_keys": entity_keys,
                "place": place,
                "limit": limit,
                "offset": offset,
            },
        )
