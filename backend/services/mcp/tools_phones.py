"""MCP tools for Cellebrite phones, movements, Pattern of Life, and phone-to-ledger cross-silo reads."""
from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from services.mcp.bridge import invoke_agent_read_tool, invoke_direct_read
from services.mcp.movement_tools import phone_contacts_in_period, phone_movement_summary


def register(mcp: FastMCP) -> None:
    @mcp.tool()
    def phone_coverage(case_id: str) -> dict[str, Any]:
        """List every phone extraction in the case: owner, standing, ingestion state, device timezone, first/last event dates, and deleted counts.

        Always call this before drawing conclusions from phone data so you know which phones are
        extracted, what date spans they cover, and whether any extraction is incomplete.
        """
        return invoke_agent_read_tool(case_id, "phone_coverage", {})

    @mcp.tool()
    def resolve_phone_person(
        case_id: str,
        query: str,
        include_suggestions: bool = True,
        limit: int = 20,
    ) -> dict[str, Any]:
        """Resolve a person's name, phone number, email, or handle across phone identities AND dossier links/suggestions.

        Combines phone identity lookup (`phone_find_people`) with dossier-to-phone resolution
        (`get_person_phones`) and optionally open identity suggestions so you never miss unlinked
        phone handles or numbers belonging to a subject.
        """
        def _run(db, cid, _user):
            from services.agent import phone_cross_tools as pct
            from services.agent import phone_tools as pt

            conn = db.connection()
            identities = pt.find_people(conn, cid, query, limit=limit)
            dossier_phones = pct.person_phones(conn, cid, query)
            out: dict[str, Any] = {
                "query": query,
                "phone_identities": identities,
                "dossier_phone_links": dossier_phones,
            }
            if include_suggestions:
                try:
                    from services.phone import identity_decisions

                    sugs = identity_decisions.candidate_rows(db, cid)
                    q_low = query.strip().casefold()
                    matched = [
                        s for s in (sugs or [])
                        if q_low in str(s).casefold()
                    ][:20]
                    out["matching_identity_suggestions"] = matched
                except Exception:
                    out["matching_identity_suggestions"] = []
            return out

        return invoke_direct_read(case_id, "resolve_phone_person", _run)

    @mcp.tool()
    def get_phone_contacts_in_period(
        case_id: str,
        person: str | None = None,
        phone: str | None = None,
        start: str | None = None,
        end: str | None = None,
        include_groups: bool = True,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Summarize who a person or phone communicated with during a date window (e.g. calendar year 2022).

        Returns exact message/call counts, first and last contact in the window, and a ranked list
        of top counterparties with their saved names and date spans. Use this first for a full-year
        communications overview, then call `phone_messages` to read key threads in full.
        """
        return invoke_direct_read(
            case_id,
            "get_phone_contacts_in_period",
            lambda db, cid, _user: phone_contacts_in_period(
                db.connection(),
                cid,
                person=person,
                phone=phone,
                start=start,
                end=end,
                include_groups=include_groups,
                limit=limit,
            ),
        )

    @mcp.tool()
    def phone_messages(
        case_id: str,
        people: list[str] | None = None,
        mode: Literal["between", "any"] = "any",
        start: str | None = None,
        end: str | None = None,
        phones: list[str] | None = None,
        kinds: list[Literal["message", "call", "email"]] | None = None,
        search: str | None = None,
        include_groups: bool = False,
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Read full phone messages, calls, and emails involving `people` (`mode='any'`) or strictly between them (`mode='between'`), oldest first.

        Filter by `start`/`end` (`YYYY-MM-DD` or ISO instant), `phones`, `kinds`, or `search`.
        Repeated copies across phones are collapsed; deleted records are explicitly flagged; every
        row carries a `rec://` citation and local/UTC timestamps.
        """
        return invoke_agent_read_tool(
            case_id,
            "phone_messages",
            {
                "people": people or [],
                "mode": mode,
                "start": start,
                "end": end,
                "phones": phones or [],
                "kinds": kinds or [],
                "search": search,
                "include_groups": include_groups,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def phone_record(case_id: str, record: str) -> dict[str, Any]:
        """Inspect full detail of one phone record by UUID or `rec://` citation, including attachment OCR and voice-note transcripts.

        Use this when a message or call references an attachment (photo, voice note, document) or
        when you need full metadata and investigator corrections on a specific record.
        """
        return invoke_agent_read_tool(case_id, "phone_record", {"record": record})

    @mcp.tool()
    def get_phone_movement_summary(
        case_id: str,
        person: str | None = None,
        phone: str | None = None,
        start: str | None = None,
        end: str | None = None,
        zone: Literal["device", "case", "UTC"] = "device",
        offset: int = 0,
        limit: int = 90,
    ) -> dict[str, Any]:
        """Summarize phone location observations across a broad period (e.g. all of 2022) by spatial cluster (~1.1 km) and by local day.

        ALWAYS call this BEFORE `phone_places` when reconstructing movements across months or a year:
        it returns the top visited areas (with optional offline place names), daily movement arc,
        source breakdown (GPS/Wi-Fi/cell/text-placed), undated/unplaced coverage gaps, and sample `rec://`
        citations. Then drill into interesting dates with `phone_places` or `get_activity_timeline`.
        Device positions record where the handset was, not proof of who carried it.
        """
        return invoke_direct_read(
            case_id,
            "get_phone_movement_summary",
            lambda db, cid, _user: phone_movement_summary(
                db.connection(),
                cid,
                person=person,
                phone=phone,
                start=start,
                end=end,
                zone=zone,
                offset=offset,
                limit=limit,
            ),
        )

    @mcp.tool()
    def phone_places(
        case_id: str,
        start: str | None = None,
        end: str | None = None,
        phones: list[str] | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Read individual raw phone location points (`lat`, `lon`, `accuracy_m`, `instant`, `source`, `rec://`) in a narrow window.

        Use `get_phone_movement_summary` first for multi-week or full-year overviews, then call
        `phone_places` on specific dates or hours where you need exact point-level coordinates and accuracy.
        """
        return invoke_agent_read_tool(
            case_id,
            "phone_places",
            {"start": start, "end": end, "phones": phones or [], "offset": offset, "limit": limit},
        )

    @mcp.tool()
    def get_routine_deviations(
        case_id: str,
        person: str | None = None,
        phone: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        zone: Literal["device", "case", "UTC"] = "device",
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Identify a subject's routine phone places (home/work/frequent areas) and every day in `start_date`..`end_date` that broke routine.

        Ideal for finding travel, unusual trips, or off-pattern days across a full year (e.g.
        `start_date='2022-01-01', end_date='2022-12-31'`). Flagged days reflect unusual device
        positions, not proof of why the device moved.
        """
        return invoke_direct_read(
            case_id,
            "get_routine_deviations",
            lambda db, cid, _user: _call_pct(
                "routine_deviations",
                db,
                cid,
                person=person,
                phone=phone,
                start_date=start_date,
                end_date=end_date,
                zone=zone,
                offset=offset,
                limit=limit,
            ),
        )

    @mcp.tool()
    def get_phone_colocation(
        case_id: str,
        start: str,
        end: str,
        mode: Literal["company", "together_apart"] = "company",
        person: str | None = None,
        phone: str | None = None,
        other_person: str | None = None,
        other_phone: str | None = None,
        window_minutes: float = 5.0,
        include_synced: bool = False,
        zone: Literal["device", "case", "UTC"] = "case",
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Analyze which phones were physically together or apart over a date window (`start`..`end`).

        - `mode='company'` (default, up to 400 days — covers a full year in one call): compares one
          `person`/`phone` against all other case phones (or one `other_person`/`other_phone`),
          returning graded strength, quarter-hours together/apart, night & day dates together,
          median/max distances, and `rec://` citations.
        - `mode='together_apart'`: fine-grained pair comparison (`person`/`phone` vs `other_person`/`other_phone`)
          returning exact compatible/separated episodes and compared pairs.
        """
        if mode == "together_apart":
            return invoke_direct_read(
                case_id,
                "get_phone_colocation",
                lambda db, cid, _user: _call_pct(
                    "together_apart",
                    db,
                    cid,
                    start,
                    end,
                    person_a=person,
                    phone_a=phone,
                    person_b=other_person,
                    phone_b=other_phone,
                    window_minutes=window_minutes,
                    include_synced=include_synced,
                    offset=offset,
                    limit=limit,
                ),
            )
        return invoke_direct_read(
            case_id,
            "get_phone_colocation",
            lambda db, cid, _user: _call_pct(
                "phone_company",
                db,
                cid,
                start,
                end,
                phone=phone,
                person=person,
                other_phone=other_phone,
                other_person=other_person,
                zone=zone,
                offset=offset,
                limit=limit,
            ),
        )

    @mcp.tool()
    def get_activity_timeline(
        case_id: str,
        person: str | None = None,
        phone: str | None = None,
        day: str | None = None,
        start: str | None = None,
        end: str | None = None,
        lanes: list[
            Literal["communications", "interaction", "places", "money", "device_state", "others", "passive"]
        ]
        | None = None,
        zone: Literal["device", "case", "UTC"] = "device",
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Read a subject's Pattern-of-Life timeline across up to 7 lanes (communications, device interaction, places, money, device state, others, passive).

        - Pass `day='YYYY-MM-DD'` for one full day with hour-by-hour availability and chronological events.
        - Or pass `start='YYYY-MM-DD'` and `end='YYYY-MM-DD'` (up to 62 days per call) for per-day
          lane counts across the whole period plus items and document mentions naming the person.
        """
        if day:
            return invoke_direct_read(
                case_id,
                "get_activity_timeline",
                lambda db, cid, _user: _call_pct(
                    "day_activity",
                    db,
                    cid,
                    day,
                    person=person,
                    phone=phone,
                    lanes=tuple(lanes) if lanes else ("communications", "interaction", "places", "money"),
                    zone=zone,
                    offset=offset,
                    limit=limit,
                ),
            )
        if not (start and end):
            return {
                "tool": "get_activity_timeline",
                "status": "error",
                "error": "Provide either day='YYYY-MM-DD' for a single day, or both start and end ('YYYY-MM-DD', up to 62 days).",
            }
        return invoke_direct_read(
            case_id,
            "get_activity_timeline",
            lambda db, cid, _user: _call_pct(
                "period_activity",
                db,
                cid,
                start,
                end,
                person=person,
                phone=phone,
                lanes=tuple(lanes) if lanes else ("communications", "places", "money"),
                zone=zone,
                offset=offset,
                limit=limit,
            ),
        )

    @mcp.tool()
    def get_phone_analyses(
        case_id: str,
        approach: Literal[
            "plans",
            "deletion_timeline",
            "relationships",
            "awareness",
            "device_users",
            "other_devices",
            "message_reconciliation",
            "monitoring_apps",
            "near_identical_pictures",
        ],
        kind: str | None = None,
        strength: Literal["strong", "moderate", "weak", "faint"] | None = None,
        phone: str | None = None,
        start: str | None = None,
        end: str | None = None,
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Read stored forensic phone analyses: calendar/check-in plans vs location (`plans`), deleted messages/gaps (`deletion_timeline`), relationship volume shifts (`relationships`), read/reply patterns (`awareness`), shared devices/accounts (`other_devices`, `device_users`), cross-phone message discrepancies (`message_reconciliation`), spyware/monitoring apps (`monitoring_apps`), or visually similar forwarded images (`near_identical_pictures`)."""
        if approach == "monitoring_apps":
            return invoke_agent_read_tool(
                case_id,
                "get_monitoring_app_indicators",
                {"start": start, "end": end, "offset": offset, "limit": limit},
            )
        if approach == "near_identical_pictures":
            return invoke_agent_read_tool(
                case_id,
                "get_near_identical_pictures",
                {"strength": strength, "offset": offset, "limit": limit},
            )
        return invoke_agent_read_tool(
            case_id,
            "get_analysis_results",
            {
                "approach": approach,
                "kind": kind,
                "strength": strength,
                "phone": phone,
                "start": start,
                "end": end,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def get_contact_and_money_between(
        case_id: str,
        person_a: str | None = None,
        identity_a: str | None = None,
        person_b: str | None = None,
        identity_b: str | None = None,
        start: str | None = None,
        end: str | None = None,
        with_records: bool = False,
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Cross-silo check between two people/identities: all phone messages/calls/emails AND all reconciled financial ledger money (`p0`-`p2` summed, `p3` separate).

        Set `with_records=True` to also include up to 25 underlying messages/calls/emails in full
        alongside the counts and money totals. Never silently returns zero when one side has no
        linked phone identity — states unlinked/suggested pairs explicitly.
        """
        return invoke_direct_read(
            case_id,
            "get_contact_and_money_between",
            lambda db, cid, _user: _call_contact_and_money(
                db,
                cid,
                person_a=person_a,
                identity_a=identity_a,
                person_b=person_b,
                identity_b=identity_b,
                start=start,
                end=end,
                with_records=with_records,
                offset=offset,
                limit=limit,
            ),
        )

    @mcp.tool()
    def get_payment_conversation(
        case_id: str,
        payment: str,
        person_a: str | None = None,
        person_b: str | None = None,
        hours: float = 2.0,
        days: float | None = None,
        offset: int = 0,
        limit: int = 40,
    ) -> dict[str, Any]:
        """Read phone messages, calls, and emails between a payment's parties right around the payment time or bank alert minute.

        Pass `payment` as a `txn://` link, UUID, or reference ID from `get_financial_transactions`.
        If no messages are found, explicitly classifies why (no shared thread, outside extraction
        coverage, deleted messages, or no messages in window).
        """
        return invoke_agent_read_tool(
            case_id,
            "get_payment_conversation",
            {
                "payment": payment,
                "person_a": person_a,
                "person_b": person_b,
                "hours": hours,
                "days": days,
                "offset": offset,
                "limit": limit,
            },
        )

    @mcp.tool()
    def get_phone_money_signals(
        case_id: str,
        mode: Literal["readings", "matches", "leads"] = "matches",
        outcome: Literal["corroborated", "near_amount", "several_candidates"] | None = None,
        strength: Literal["strong", "moderate", "weak", "faint"] | None = None,
        phones: list[str] | None = None,
        person: str | None = None,
        direction: Literal["credit", "debit"] | None = None,
        start: str | None = None,
        end: str | None = None,
        offset: int = 0,
        limit: int = 25,
    ) -> dict[str, Any]:
        """Read bank alerts, transfer texts, and payment notices extracted from phones (`proof_class='p4'` — never statement-verified).

        - `mode='matches'` (default): phone money alerts paired against ledger `txn://` rows with rule strength.
        - `mode='readings'`: raw Approach 1 phone money readings.
        - `mode='leads'`: missing bank accounts and uncovered statement months implied by phone bank alerts.
        NEVER add `p4` alert amounts into statement-verified ledger totals.
        """
        if mode == "readings":
            return invoke_agent_read_tool(
                case_id,
                "phone_money_readings",
                {"outcome": outcome, "offset": offset, "limit": limit},
            )
        if mode == "leads":
            return invoke_agent_read_tool(
                case_id,
                "get_money_signal_leads",
                {"offset": offset, "limit": limit},
            )
        return invoke_agent_read_tool(
            case_id,
            "get_money_signal_matches",
            {
                "outcome": outcome,
                "strength": strength,
                "phones": phones or [],
                "person": person,
                "direction": direction,
                "start": start,
                "end": end,
                "offset": offset,
                "limit": min(int(limit), 25),
            },
        )


def _call_pct(func_name: str, db, case_id: str, *args, **kwargs) -> dict[str, Any]:
    from services.agent import phone_cross_tools as pct

    fn = getattr(pct, func_name)
    return fn(db.connection(), case_id, *args, **kwargs)


def _call_contact_and_money(db, case_id: str, **kwargs) -> dict[str, Any]:
    """Thread-safe call to ``contact_and_money_between`` with suggested identities enabled."""
    from services.agent import phone_cross_tools as pct

    return pct.contact_and_money_between(db.connection(), case_id, suggestions=True, **kwargs)
