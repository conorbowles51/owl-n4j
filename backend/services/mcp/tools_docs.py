"""MCP tools for evidence file inventory, cross-silo search, document reading, interviews, and transcripts."""
from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from services.mcp.bridge import invoke_agent_read_tool


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def get_evidence_files(
        case_id: str,
        state: Literal["processed", "unprocessed", "processing", "failed"] | None = None,
        name: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List visible evidence files in the case with their processing state (`processed`, `unprocessed`, `failed`) and IDs.

        Failed files are listed first with plain-language error reasons. Use this to verify document
        coverage before claiming a document is absent, and to obtain `evidence_file_id` values for
        `get_document_text` or `get_transcript`.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_evidence_files",
            {"state": state, "name": name, "offset": offset, "limit": limit},
        )

    @mcp.tool()
    def search_case(
        case_id: str,
        query: str,
        mode: Literal["both", "exact", "meaning"] = "both",
        group: Literal[
            "messages",
            "calls",
            "emails",
            "people",
            "records",
            "documents",
            "machine_text",
            "message_windows",
        ]
        | None = None,
        areas: list[
            Literal[
                "phone_text",
                "ledger",
                "accounts",
                "judgements",
                "trails",
                "statement_pages",
                "casework",
                "timeline",
                "parties",
                "transcripts",
                "translations",
                "relationships",
                "entities",
                "documents",
                "graph",
            ]
        ]
        | None = None,
        phones: list[str] | None = None,
        person: str | None = None,
        start: str | None = None,
        end: str | None = None,
        min_grade: Literal["strong", "moderate"] | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Unified search across all silos in a case (documents, phone messages/calls/emails, ledger, graph, casework, transcripts).

        - `mode='both'` (default): runs folded exact-word search across groups AND hybrid semantic search (`search_by_meaning`).
        - `mode='exact'`: fast zero-LLM exact/folded-word search; pass `group` to page through one specific group.
        - `mode='meaning'`: pure hybrid semantic + reranked search across up to 15 areas (`areas`, `person`, `min_grade`).
        IMPORTANT: Date bounds (`start`/`end`, `YYYY-MM-DD`) do NOT filter undated document passages or phone
        message bodies in semantic mode — pair with `phone_messages`, `get_timeline_events`, and
        `get_financial_transactions` for strict year/date scoping.
        """
        if mode == "meaning":
            return invoke_agent_read_tool(
                case_id,
                "search_by_meaning",
                {
                    "query": query,
                    "areas": areas or [],
                    "phones": phones or [],
                    "person": person,
                    "start": start,
                    "end": end,
                    "min_grade": min_grade,
                    "offset": offset,
                    "limit": min(int(limit), 50),
                },
            )
        return invoke_agent_read_tool(
            case_id,
            "search_case",
            {
                "query": query,
                "group": group,
                "exact": mode == "exact",
                "phones": phones or [],
                "start": start,
                "end": end,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def search_documents(
        case_id: str,
        query: str,
        limit: int = 20,
        offset: int = 0,
        exact: bool = False,
        include_below_floor: bool = False,
    ) -> dict[str, Any]:
        """Search case document passages (letters, reports, contracts, proffers, invoices), excluding noisy monthly bank statements.

        Uses hybrid semantic + keyword search by default (`exact=False`, gracefully falling back to
        Postgres word search if Chroma/embeddings are unavailable). Pass `exact=True` for strict
        non-semantic passage lookup. Follow up on hits with `get_document_text` to read full pages.
        """
        return invoke_agent_read_tool(
            case_id,
            "search_documents",
            {
                "query": query,
                "limit": limit,
                "offset": offset,
                "exact": exact,
                "include_below_floor": include_below_floor,
            },
        )

    @mcp.tool()
    def search_exact_words(
        case_id: str,
        words: str,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Exact case-insensitive literal substring search across every stored document's extracted text (`evidence_document_text`).

        Zero LLM/embedding cost; returns exact occurrence totals, `doc://<id>/<page>` citations,
        reader quality (OCR vs text layer), and `documents_without_text` count. Ideal for exact
        names, flight numbers, account endings, addresses, or plate numbers.
        """
        return invoke_agent_read_tool(
            case_id,
            "search_exact_words",
            {"words": words, "limit": limit, "offset": offset},
        )

    @mcp.tool()
    def get_document_text(
        case_id: str,
        evidence_file_id: str,
        page_offset: int = 0,
        page_limit: int = 10,
        expected_revision: str | None = None,
    ) -> dict[str, Any]:
        """Read stored extracted text of one evidence file page-by-page, with `doc://<id>/<page>` citations.

        Obtain `evidence_file_id` from `get_evidence_files`, `search_documents`, or `search_exact_words`.
        When reading continuation pages (`page_offset > 0`), pass the `revision` (`content_sha256`)
        returned on the first page as `expected_revision`.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_document_text",
            {
                "evidence_file_id": evidence_file_id,
                "page_offset": page_offset,
                "page_limit": page_limit,
                "expected_revision": expected_revision,
            },
        )

    @mcp.tool()
    def get_interviews(
        case_id: str,
        dossier: str | None = None,
        offset: int = 0,
        limit: int = 30,
    ) -> dict[str, Any]:
        """List dossier interviews (participants, notes, attached files) and audio/video recordings with transcript review states.

        Optionally filter by `dossier` (name or UUID). Use the returned evidence file IDs with
        `get_transcript` to read full interview/recording transcripts.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_interviews",
            {"dossier": dossier, "offset": offset, "limit": limit},
        )

    @mcp.tool()
    def get_transcript(
        case_id: str,
        evidence: str,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Read one audio/video recording's transcript in 12,000-character pages (working revision if saved, else machine transcript).

        Pass `evidence` (evidence file UUID or filename from `get_interviews` or `get_evidence_files`).
        Always note the returned `review` state (e.g. unreviewed machine transcript vs reviewed).
        """
        return invoke_agent_read_tool(
            case_id,
            "get_transcript",
            {"evidence": evidence, "offset": offset},
        )
