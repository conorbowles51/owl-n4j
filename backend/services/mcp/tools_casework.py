"""MCP tools for dossiers, investigator casework (notes, findings, tasks, deadlines), theories, and confirmed glossary."""
from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from services.mcp.bridge import invoke_agent_read_tool


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def list_dossiers(
        case_id: str,
        search: str | None = None,
        include_archived: bool = False,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List dossiers (people and organizations) in the case with their IDs, roles, and counts of links, assessments, and interviews.

        Call this early when investigating a named person or company to obtain their `dossier_id`
        for `get_dossier` and to see existing curated profiles.
        """
        return invoke_agent_read_tool(
            case_id,
            "list_dossiers",
            {
                "search": search,
                "include_archived": include_archived,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def get_dossier(case_id: str, dossier: str) -> dict[str, Any]:
        """Read one dossier by UUID or person/org name: summary, contacts, linked graph entity, assessments, interviews, and resolved citations (`rec://`, `doc://`).

        Flags `link_state` whenever a linked phone record was corrected or updated after linking,
        and states provenance (`ai_assisted` vs investigator-authored) on assessments.
        """
        return invoke_agent_read_tool(case_id, "get_dossier", {"dossier": dossier})

    @mcp.tool()
    def get_casework(
        case_id: str,
        surface: Literal["entries", "tasks", "deadlines", "pinned_evidence", "glossary", "reports"] = "entries",
        kinds: list[str] | None = None,
        search: str | None = None,
        tag: str | None = None,
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Read existing investigator casework so your report builds on confirmed notes, findings, and case context.

        - `surface='entries'` (default): workspace notes, findings, and theories (`kinds`, `search`, `tag` filters).
        - `surface='tasks' | 'deadlines' | 'pinned_evidence'`: active case tasks, deadlines, or pinned evidence.
        - `surface='glossary'`: person-confirmed code words and slang terms with phone & ledger citations.
        - `surface='reports'`: previously saved financial/casework reports.
        """
        if surface in {"tasks", "deadlines", "pinned_evidence"}:
            return invoke_agent_read_tool(
                case_id,
                "get_case_work",
                {"kind": surface, "offset": offset, "limit": limit},
            )
        if surface == "glossary":
            return invoke_agent_read_tool(case_id, "get_glossary", {"offset": offset, "limit": limit})
        if surface == "reports":
            return invoke_agent_read_tool(case_id, "get_reports", {"offset": offset, "limit": limit})
        return invoke_agent_read_tool(
            case_id,
            "get_casework",
            {"kinds": kinds, "search": search, "tag": tag, "offset": offset, "limit": limit},
        )

    @mcp.tool()
    def get_theory(case_id: str, theory: str) -> dict[str, Any]:
        """Read one investigative theory in full: thesis statement, supporting/contradicting/context additions (with member items), and narratives.

        Obtain theory IDs or titles via `get_casework(surface='entries', kinds=['theory'])`.
        Model-written additions and narratives are clearly marked as unconfirmed readings.
        """
        return invoke_agent_read_tool(case_id, "get_theory", {"theory": theory})
