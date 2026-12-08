"""MCP tools for financial forensics: coverage, continuity, transactions, totals, transfers, trades, and audit trail."""
from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from services.mcp.bridge import invoke_agent_read_tool


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def get_financial_coverage(
        case_id: str,
        account_ids: list[str] | None = None,
        account_holders: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        currency: str | None = None,
        population: Literal["admitted", "all"] | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Inspect registered financial accounts, imported statement periods, zero-payment accounts, and statements still outside the ledger.

        Call this before querying financial transactions so you know exact `account_id` values,
        currencies, date coverage, and whether statements are waiting in the review queue.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_financial_coverage",
            {
                "account_ids": account_ids,
                "account_holders": account_holders,
                "start_date": start_date,
                "end_date": end_date,
                "currency": currency,
                "population": population,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def get_statement_continuity(
        case_id: str,
        account: str,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Check one financial account's statement run: opening/closing balances, gaps, breaks, overlaps, and excluded periods.

        Always call this before stating there was no spending or activity in a given month — a
        missing statement period is a coverage gap, not proof of zero activity.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_statement_continuity",
            {"account": account, "offset": offset, "limit": limit},
        )

    @mcp.tool()
    def get_financial_transactions(
        case_id: str,
        start_date: str | None = None,
        end_date: str | None = None,
        account_ids: list[str] | None = None,
        account_holders: list[str] | None = None,
        currency: str | None = None,
        direction: Literal["credit", "debit"] | None = None,
        categories: list[str] | None = None,
        search: str = "",
        search_mode: Literal["terms", "text", "boolean"] = "terms",
        exact: bool = False,
        minimum_minor: str | None = None,
        maximum_minor: str | None = None,
        records: Literal["transactions", "excluded", "incomplete"] = "transactions",
        offset: int = 0,
        limit: int = 50,
        expected_revision: str | None = None,
    ) -> dict[str, Any]:
        """Read imported financial ledger transactions with effective investigator-corrected values, readable currency amounts, and `txn://`/`doc://` citations.

        Filter by `start_date`/`end_date` (`YYYY-MM-DD`), `account_ids`, `account_holders`, `direction`,
        `currency`, or `search` (e.g. airline/hotel/merchant/person names). With `exact=True`, search
        acts as a strict filter with complete totals; with `exact=False` (default when `search` is set),
        ranks by meaning/abbreviations and puts exact-word totals in `exact_words`. Every minor-unit
        amount includes a formatted currency string beside it — always quote the formatted amount.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_financial_transactions",
            {
                "start_date": start_date,
                "end_date": end_date,
                "account_ids": account_ids,
                "account_holders": account_holders,
                "currency": currency,
                "direction": direction,
                "categories": categories,
                "search": search,
                "search_mode": search_mode,
                "exact": exact,
                "minimum_minor": minimum_minor,
                "maximum_minor": maximum_minor,
                "records": records,
                "mode": "transactions",
                "offset": offset,
                "limit": limit,
                "expected_revision": expected_revision,
            },
        )

    @mcp.tool()
    def analyze_financial_transactions(
        case_id: str,
        group_by: Literal["account", "month", "counterparty", "category"] = "month",
        start_date: str | None = None,
        end_date: str | None = None,
        account_ids: list[str] | None = None,
        account_holders: list[str] | None = None,
        currency: str | None = None,
        direction: Literal["credit", "debit"] | None = None,
        categories: list[str] | None = None,
        search: str = "",
        search_mode: Literal["terms", "text", "boolean"] = "terms",
        minimum_minor: str | None = None,
        maximum_minor: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Compute exact server-side financial totals across ALL matching imported ledger rows, grouped by month, account, counterparty, or category.

        Use this instead of summing paged rows manually or summing Neo4j graph amounts. Currencies
        and account types are never mixed. Note that `group_by='counterparty'` groups by printed text
        labels, not reviewed identities — use `get_money_between` for authoritative party-to-party totals.
        """
        return invoke_agent_read_tool(
            case_id,
            "analyze_financial_transactions",
            {
                "group_by": group_by,
                "start_date": start_date,
                "end_date": end_date,
                "account_ids": account_ids,
                "account_holders": account_holders,
                "currency": currency,
                "direction": direction,
                "categories": categories,
                "search": search,
                "search_mode": search_mode,
                "minimum_minor": minimum_minor,
                "maximum_minor": maximum_minor,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def get_money_between(
        case_id: str,
        party_a: str,
        party_b: str,
        start_date: str | None = None,
        end_date: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Compute authoritative money totals between two reviewed identities (`party:<id>`, `account:<id>`, or `entity:<key>`), A->B and B->A per currency.

        Sums statement-verified `p0`-`p2` payments per currency while keeping `p3` (unverified) and
        `p4` (phone alert) counts strictly separate, and reports open judgement calls behind the total.
        Do not pass bare printed names — resolve IDs via `list_dossiers`, `get_financial_coverage`, or
        `search_graph_entities` first.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_money_between",
            {
                "party_a": party_a,
                "party_b": party_b,
                "start_date": start_date,
                "end_date": end_date,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def find_connected_payments(
        case_id: str,
        mode: Literal["connected", "onward", "other_legs", "transfer_pairs", "account_mentions"] = "transfer_pairs",
        payment: str | None = None,
        search: str | None = None,
        strength: Literal["strong", "moderate", "weak", "faint"] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Trace money movement across accounts using rule-graded linkage candidates (never confirmed links unless stated).

        - `mode='transfer_pairs'`: case-wide same-currency, same-amount candidate transfers between accounts (supports `strength`, `start_date`, `end_date`).
        - `mode='connected'` / `'onward'`: for one `payment` (`txn://` or UUID), find possible other sides or onward spend.
        - `mode='other_legs'`: for one `payment`, find candidate other legs and explain which leg supplied the shown counterparty name.
        - `mode='account_mentions'`: find labelled account numbers printed in payment descriptions that lack imported statements.
        """
        if mode == "transfer_pairs":
            return invoke_agent_read_tool(
                case_id,
                "get_transfer_pairs",
                {
                    "strength": strength,
                    "start_date": start_date,
                    "end_date": end_date,
                    "offset": offset,
                    "limit": limit,
                },
            )
        if mode == "other_legs":
            if not payment:
                return {"tool": "find_connected_payments", "status": "error", "error": "mode='other_legs' requires a payment UUID or txn:// link."}
            return invoke_agent_read_tool(case_id, "get_payment_other_legs", {"payment": payment})
        if mode == "account_mentions":
            return invoke_agent_read_tool(
                case_id,
                "get_account_mentions",
                {"search": search, "show": "missing", "offset": offset, "limit": limit},
            )
        if not payment:
            return {"tool": "find_connected_payments", "status": "error", "error": f"mode={mode!r} requires a payment UUID or txn:// link."}
        return invoke_agent_read_tool(
            case_id,
            "find_connected_payments",
            {"payment": payment, "mode": mode, "search": search, "offset": offset, "limit": limit},
        )

    @mcp.tool()
    def get_trades(
        case_id: str,
        kind: Literal["trades", "holdings", "both"] = "both",
        instrument: str | None = None,
        account_id: str | None = None,
        side: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Read brokerage trades and security holdings with server-computed per-instrument totals and cash-leg `txn://` links.

        Filter by `date_from`/`date_to` (`YYYY-MM-DD`), `instrument`, `account_id`, or `side`.
        Preserves whether rows came from an unconfirmed model reading or human confirmation.
        """
        return invoke_agent_read_tool(
            case_id,
            "get_trades",
            {
                "kind": kind,
                "instrument": instrument,
                "account_id": account_id,
                "side": side,
                "date_from": date_from,
                "date_to": date_to,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def get_financial_audit_trail(
        case_id: str,
        kind: Literal["judgement_calls", "decisions"] = "judgement_calls",
        subject: str | None = None,
        status: Literal["open", "confirmed", "corrected"] | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Inspect open/resolved financial judgement calls or human vs. model adjudication history on a subject or whole case.

        Pass `subject` as `payment:<id>`, `statement:<id>`, `period:<id>`, or `account:<id>` (or omit
        for whole-case). Use this to verify whether a suspicious reading has been confirmed or edited
        by an investigator.
        """
        if kind == "decisions":
            return invoke_agent_read_tool(
                case_id,
                "get_decisions",
                {"subject": subject, "offset": offset, "limit": limit},
            )
        return invoke_agent_read_tool(
            case_id,
            "get_judgement_calls",
            {"subject": subject, "status": status, "offset": offset, "limit": limit},
        )
