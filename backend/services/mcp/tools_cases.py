"""MCP tools for discovering cases and orienting on a case's full cross-silo coverage."""
from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy import text

from services.mcp.auth import list_accessible_cases
from services.mcp.bridge import (
    invoke_agent_read_tool,
    invoke_case_agnostic_read,
    invoke_direct_read,
)


def _safe_scalar(db, sql: str, params: dict[str, Any]) -> int | None:
    try:
        val = db.execute(text(sql), params).scalar()
        return int(val or 0)
    except Exception:
        return None


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def list_cases(include_archived: bool = False) -> dict[str, Any]:
        """List every Loupe case you are authorized to view, with case IDs, names, descriptions, and roles.

        Always call this first when you do not yet have a `case_id` UUID. Use the returned `case_id`
        in all subsequent case-scoped tool calls. Set `include_archived=True` only when searching
        archived investigations.
        """
        return invoke_case_agnostic_read(
            "list_cases",
            lambda db, principal: {
                "cases": (cases := list_accessible_cases(db, principal, include_archived=include_archived)),
                "total": len(cases),
                "summary": f"Found {len(cases)} accessible case(s).",
            },
        )

    @mcp.tool()
    def get_case_overview(case_id: str) -> dict[str, Any]:
        """Get a one-shot inventory of all data silos in a case: Neo4j graph, Evidence files, Financial ledger, Phones, and Dossiers.

        Call this right after `list_cases` so you know which data sources exist in the case before
        searching. Never treat an empty Neo4j graph as an empty case — a case may hold phones,
        financial statements, or unprocessed evidence files.
        """
        base = invoke_agent_read_tool(case_id, "get_case_overview", {})
        if base.get("status") == "error":
            return base

        # Enrich with lightweight Postgres silo counts (evidence, financial, dossiers, timezone)
        extra = invoke_direct_read(
            case_id,
            "get_case_overview",
            lambda db, cid, _user: _collect_silo_counts(db, cid),
        )
        if extra.get("status") != "error" and isinstance(base.get("data"), dict) and isinstance(extra.get("data"), dict):
            base["data"]["silo_counts"] = extra["data"]
        return base

    @mcp.tool()
    def get_case_configuration(case_id: str) -> dict[str, Any]:
        """Read the case title, description, status, active investigative mandate, context fields, and default phone region.

        Use this at the start of an investigation to understand the case's scope, timezone/region
        conventions, and investigator-defined mandate or context notes.
        """
        return invoke_agent_read_tool(case_id, "get_case_configuration", {})


def _collect_silo_counts(db, case_id: str) -> dict[str, Any]:
    from services.agent import local_times

    params = {"c": str(case_id)}
    evidence_total = _safe_scalar(
        db, "SELECT count(*) FROM evidence_files WHERE case_id = :c AND deleted_at IS NULL", params
    )
    evidence_failed = _safe_scalar(
        db,
        "SELECT count(*) FROM evidence_files WHERE case_id = :c AND deleted_at IS NULL AND status = 'failed'",
        params,
    )
    financial_accounts = _safe_scalar(
        db, "SELECT count(*) FROM financial_accounts WHERE case_id = :c", params
    )
    financial_periods = _safe_scalar(
        db, "SELECT count(*) FROM financial_statement_periods WHERE case_id = :c", params
    )
    financial_txns = _safe_scalar(
        db,
        "SELECT count(*) FROM financial_transactions WHERE case_id = :c AND superseded_by_id IS NULL",
        params,
    )
    dossiers = _safe_scalar(
        db, "SELECT count(*) FROM case_profiles WHERE case_id = :c", params
    )
    try:
        tz = local_times.case_zone_name(case_id)
    except Exception:
        tz = None
    return {
        "case_timezone": tz,
        "evidence_files": {"total": evidence_total, "failed": evidence_failed},
        "financial": {
            "accounts": financial_accounts,
            "statement_periods": financial_periods,
            "active_transactions": financial_txns,
        },
        "dossiers": dossiers,
    }
