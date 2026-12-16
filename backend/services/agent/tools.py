from __future__ import annotations

import functools
import uuid
import logging
import re
from contextlib import contextmanager
from datetime import date
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any, Callable, ContextManager, Literal

from neo4j import READ_ACCESS
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from services.agent.cypher_safety import UnsafeCypherError, repair_common_cypher, run_readonly_cypher
from services.agent.citations import link_document_citations
from services.agent.json_utils import sanitize_text, to_jsonable, truncate_payload, truncate_text
from services.agent.ledger_run_cache import LedgerRunCache
from services.neo4j.driver import driver
from services.neo4j.financial_service import financial_service
from services.neo4j.geo_service import geo_service
from services.agent.result_shape import with_shape
from services.neo4j.graph_service import graph_service
from services.neo4j.timeline_service import timeline_service
from services.vector_db_service import get_vector_db_service


MAX_DIRECT_TABLE_ROWS = 10000
MAX_DIRECT_TABLE_COLUMNS = 200
MAX_DIRECT_TABLE_CELL_CHARS = 100000
MAX_DIRECT_TABLE_KEY_CHARS = 80
MAX_CHART_ROWS = 10000
MAX_CHART_SERIES = 64
MAX_CHART_CELL_CHARS = 600
ChartType = Literal["bar", "stacked_bar", "line", "area", "pie", "donut", "scatter"]
logger = logging.getLogger(__name__)
# agent-ledger B: graph money is navigation, never a total between two parties (services.financial.money_between).
GRAPH_MONEY_NOTE = ("Navigation, not a total: graph money (TRANSFERRED_TO, FinancialTransaction amounts) draws every "
                    "admitted class including p3 and knows no reviewed identity. Never sum it as money between two "
                    "parties; use get_money_between.")
_GRAPH_MONEY = re.compile(r"(?i)(TRANSFERRED_TO|FinancialTransaction|amount|SENT_PAYMENT|RECEIVED_PAYMENT)")
_AGGREGATE = re.compile(r"(?i)\b(sum|avg|count)\s*\(")


def _second(match: dict[str, Any]) -> int | None:
    """The second of a recording a word hit is heard or seen at."""
    return None if match.get("start_seconds") is None else int(match["start_seconds"])


def graph_money_query(query: str) -> bool:
    """A Cypher that reads graph money and aggregates it (a sum, average or count over amounts or payments)."""
    return bool(_GRAPH_MONEY.search(query or "") and _AGGREGATE.search(query or ""))


@contextmanager
def _financial_session():
    from postgres.session import _get_session_local
    from sqlalchemy import text
    with _get_session_local()() as session:
        if session.get_bind().dialect.name == "postgresql":
            # All reads within one tool call describe one committed state.
            # Per-transaction settings are released on close and never change
            # the isolation or permissions of an ingestion/edit connection.
            session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            session.execute(text("SET TRANSACTION READ ONLY"))
        yield session


@dataclass
class AgentToolContext:
    case_id: str
    artifact_preference: str = "auto"
    allowed_entity_keys: set[str] | None = None
    result_store: dict[str, Any] = field(default_factory=dict)
    artifact_store: dict[str, dict[str, Any]] = field(default_factory=dict)
    # A fresh read session per call sees committed investigator corrections.
    # The runner's case access check supplies case_id; models cannot override it.
    ledger_session_factory: Callable[[], ContextManager] | None = None
    # What each tool call put before the model (data and artifact, unpaged), by result id, so a page the model was
    # not shown can be read with read_tool_result_page. Set by the runner.
    model_views: dict[str, Any] = field(default_factory=dict)
    # Characters the next tool message may use (the runner sets it from the run's context budget).
    page_budget_chars: int | None = None
    # How often each result was read again whole, by the tool result it came from: every read_tool_result_page
    # output's own id maps to that first result, so a read of a re-read is the same result. The page reads made,
    # by (that result, path, offset). Also the facts the agent noted with their citations (lx-agentfit B).
    rereads: dict[str, int] = field(default_factory=dict)
    reread_source: dict[str, str] = field(default_factory=dict)
    page_reads: set[tuple[str, tuple, int]] = field(default_factory=set)
    working_notes: list[dict[str, Any]] = field(default_factory=list)
    # Deep investigation (services.agent.deep_investigation): the run's checklist and notebook; None on a normal run.
    deep_plan: dict[str, Any] | None = None
    # Calls made of the tools that do not count against the investigative budget (graph.FREE_TOOLS).
    free_calls: int = 0
    # lx-agentfit N: of those, the re-reads and page reads (notes are capped by size instead).
    reread_calls: int = 0
    # The run's ledger captures, reused while the rows they read are unchanged (services.agent.ledger_run_cache).
    ledger_cache: Any = field(default_factory=LedgerRunCache)
    # Who the run is for and which model runs it (services.agent.proposal_tools): a proposal records it as the
    # model's work for that person. None: the run cannot propose.
    proposer: dict[str, Any] | None = None
    # All-cases mode (agent-allcases): the person the run is for, and whether they switched all-cases mode on for
    # this message. Off by default; the runner sets both from the request, never the model.
    user_id: str | None = None
    all_cases: bool = False
    # Other cases this run read (case id -> title) and the citations their results carried (href -> (id, title)).
    cases_read: dict[str, str | None] = field(default_factory=dict)
    other_case_citations: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    # The case's time zone for local times beside UTC ones (services.agent.local_times); "" once read as UTC.
    local_zone: str | None = None

    @property
    def significant_scope(self) -> bool:
        return self.allowed_entity_keys is not None

    def result(
        self,
        tool_name: str,
        data: Any,
        *,
        summary: str,
        artifact: dict[str, Any] | None = None,
        status: Literal["success", "error"] = "success",
        error: str | None = None,
    ) -> dict[str, Any]:
        result_id = f"res_{uuid.uuid4().hex[:12]}"
        if status == "success":
            # lx-agenttools D19: every read tool states total, shown, next, searched, not searched, why empty.
            data, summary = with_shape(tool_name, to_jsonable(data), summary)
        safe_data = to_jsonable(data)
        if status == "success" and isinstance(safe_data, dict):
            # lx-casesearch C: every search tool answers in one shape (total, shown, next_offset, searched,
            # not_searched, why_empty), filled from the tool's own keys
            from services.case_search import shape as search_shape
            search_shape.apply(tool_name, safe_data)
        if status == "success":
            from services.agent import local_times
            def zone():
                # Read once per run, and only for a result that holds a UTC time.
                if self.local_zone is None:
                    self.local_zone = local_times.case_zone_name(self.case_id) or ""
                return self.local_zone or None
            safe_data = local_times.annotate(safe_data, zone)
        self.result_store[result_id] = safe_data
        payload = {
            "result_id": result_id,
            "status": status,
            "summary": summary,
            "data": safe_data,
        }
        if error:
            payload["error"] = error
        if artifact:
            artifact_id = artifact.get("id")
            if artifact_id:
                self.artifact_store[str(artifact_id)] = to_jsonable(artifact)
            payload["artifact"] = artifact
        return payload


# lx-agentfit N: the working notes hold at most this many characters of facts (the recorded after-runs' p90 was
# 3,814, max 8,903). Reverse: a measured run that needed a fact the cap refused.
NOTES_MAX_CHARS = 4_000


class EmptyArgs(BaseModel):
    pass


class ClarificationOptionArgs(BaseModel):
    id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    description: str | None = None


class ClarificationArgs(BaseModel):
    question: str = Field(..., min_length=1)
    options: list[ClarificationOptionArgs] = Field(..., min_length=2, max_length=4)
    allow_free_text: bool = True
    reason: str | None = None


ANSWER_BOTH_LABEL = re.compile(r"^\W*(both|all of the above|all of these|each of these)\b", re.I)
ANSWER_BOTH = ("Not asked: one option, \"%s\", is to have every reading, so answer every reading now, each under "
               "its own heading, from this case's records. Ask only when the readings need work that cannot all be "
               "done in this run, and then say which part is answered.")


def _answer_both_option(options: list) -> str | None:
    """The label of an option that takes every other reading ("Both, for each check"), or None."""
    for option in options:
        label = str(option.get("label") or "")
        if ANSWER_BOTH_LABEL.match(label):
            return label
    return None


def _fit_on(item: str) -> bool:
    from services.agent import fit
    return fit.on(item)


def _cypher_description() -> str:
    """run_readonly_cypher's description; with agent-fit T it says what the checker accepts, what the tool is not
    for, and gives one query that runs (services.agent.tool_errors.CYPHER_EXAMPLE)."""
    from services.agent.tool_errors import CYPHER_EXAMPLE
    return ("A read-only graph query, for counts, filters and tables no graph tool gives. Not for finding entities by "
            "name (search_graph_entities), an entity's connections (get_entity_neighborhood), how two entities "
            "connect (find_paths_between_entities) or money totals (the ledger tools). Accepted: MATCH or OPTIONAL "
            "MATCH clauses, each with an optional WHERE, then RETURN, ORDER BY and a numeric LIMIT; every node and "
            "relationship scoped in its pattern, (n:Label {case_id: $case_id}) and [r:TYPE {case_id: $case_id}]. "
            "Refused: WITH, UNWIND, UNION, EXISTS, subqueries, [*] paths, maps, list comprehensions and patterns "
            "after RETURN; a list is accepted only as literal values (n.key IN ['k1', 'k2']). Example: "
            + CYPHER_EXAMPLE)


# Entities per page of a graph search (lx-searchfix B): the tool returned 10, so a name shared by many entities or a
# phrase found by meaning lost the rest without a word. 25 keeps a page whole and small (an entity is a name, a type
# and a summary); the rest are counted and paged with offset.
GRAPH_PAGE = 25


class SearchGraphEntitiesArgs(BaseModel):
    query: str = Field(..., min_length=1, description=(
        "A name, nickname, initials (D.O.), alias, key, surname (Ruiz family) or phrase. Found by name, by the names "
        "phones save for the same person, by initials and by meaning."))
    limit: int = Field(GRAPH_PAGE, ge=1, le=50)
    offset: int = Field(0, ge=0, description="Read the next page: next_offset from the last result.")
    exact: bool = Field(False, description="true: only entities whose name, key, summary, notes or alias hold the "
                        "words as typed.")


# lx-agentfit M and G: several names, keys or searches in one call (a recorded BNB2 run made 7
# search_graph_entities calls in a row, another 15 get_financial_transactions calls). Offered only with the item on,
# so the tool definitions are unchanged while it is off.
MAX_MANY = 10
# The ledger search ranks its rows with the case search's ranking model (the "search ranking" setting), as
# search_case does; without a configured model, or when it fails, rows stay in search order and say so.
LEDGER_RANK = True
GRAPH_RANK = True
DOC_RANK = True
GRAPH_LINKS = 10


class SearchGraphEntitiesManyArgs(BaseModel):
    query: str | None = Field(None, min_length=1, description="One name, alias, key, or phrase to search for.")
    queries: list[str] | None = Field(None, max_length=MAX_MANY, description=(
        "Several names to search for in one call, e.g. ['Acme Ltd', 'J. Smith']; each is answered on its own."))
    limit: int = Field(GRAPH_PAGE, ge=1, le=50, description="Entities per name.")
    offset: int = Field(0, ge=0, description="Read the next page: next_offset from the last result.")
    exact: bool = Field(False, description="true: only entities whose name, key, summary, notes or alias hold the "
                        "words as typed.")


class EntityKeysArgs(BaseModel):
    entity_key: str | None = Field(None, min_length=1, description="One exact graph node key.")
    entity_keys: list[str] | None = Field(None, max_length=MAX_MANY, description="Several exact keys in one call.")


class EntityNeighborhoodManyArgs(EntityKeysArgs):
    depth: int = Field(1, ge=1, le=3)
    relationship_types: list[str] | None = Field(None, max_length=20, description=(
        "Only these relationship types, e.g. ['WORKS_FOR', 'SENT_PAYMENT']; omit for every type."))


def _keys_given(one, many) -> list[str]:
    keys = [k for k in ([one] if one else []) + list(many or []) if k]
    keys = list(dict.fromkeys(keys))
    if not keys:
        raise ValueError("Give entity_key, or entity_keys with up to %d keys." % MAX_MANY)
    if len(keys) > MAX_MANY:
        raise ValueError("At most %d keys in one call; this call gave %d." % (MAX_MANY, len(keys)))
    return keys


class InspectGraphSchemaArgs(BaseModel):
    labels: list[str] | None = Field(
        default=None,
        description="Optional node labels to inspect, for example ['Person', 'Transaction'].",
    )
    relationship_types: list[str] | None = Field(
        default=None,
        description="Optional relationship types to inspect, for example ['SENT_PAYMENT'].",
    )
    sample_limit: int = Field(3, ge=1, le=8)


class EntityKeyArgs(BaseModel):
    entity_key: str = Field(..., min_length=1, description="Exact graph node key.")


class EntityNeighborhoodArgs(EntityKeyArgs):
    depth: int = Field(1, ge=1, le=3)


class PathArgs(BaseModel):
    source_key: str = Field(..., min_length=1)
    target_key: str = Field(..., min_length=1)
    max_depth: int = Field(4, ge=1, le=6)


# Passages per page of a document search (lx-searchfix B): the tool returned 8, so recall at 50 equalled recall at 8
# (relevance gate 17 Nov: 19 of 27 judged document records either way, 8 never returned). 25 passages, the best whole
# and the rest as excerpts cut around the match inside the agent's page budget (about 20,000 characters).
DOC_PAGE = 25


class SearchDocumentsArgs(BaseModel):
    query: str = Field(..., min_length=1)
    limit: int = Field(DOC_PAGE, ge=1, le=50)
    offset: int = Field(0, ge=0, description="Next page of documents (the result's next_offset).")
    include_below_floor: bool = Field(False, description="Also return the passages that fell below the relevance "
                                      "floor chat uses (each marked below_floor); the result says how many there are.")
    exact: bool = Field(False, description="true: the vector passages only, as before the case search (no words, no "
                        "statement pages).")


class SearchExactWordsArgs(BaseModel):
    words: str = Field(..., min_length=2, max_length=256, description="The exact words, as they would be printed.")
    limit: int = Field(8, ge=1, le=20)
    offset: int = Field(0, ge=0, description="Next page of documents (the result's next_offset).")


class ReadonlyCypherArgs(BaseModel):
    query: str = Field(..., min_length=1, description="Read-only Cypher. Must include $case_id.")
    params: dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(50, ge=1, le=200)


class TimelineArgs(BaseModel):
    event_types: list[str] | None = None
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(25, ge=1, le=100)
    people: list[str] | None = Field(None, max_length=10, description=(
        "Only events of these people or other entities: a name, alias or exact entity key each. An event counts "
        "when it is that entity or is connected to it. Names that match no entity are listed in the result."))
    text: str | None = Field(None, max_length=200, description=(
        "Only events whose name, summary or notes hold every one of these words, in any order."))
    cursor: str | None = Field(None, description="next_cursor from the previous page of graph events.")
    additions_offset: int = Field(0, ge=0, description="additions.next_offset from the previous page of investigator additions.")


class MoneyBetweenArgs(BaseModel):
    party_a: str = Field(..., description="party:<id>, account:<id> or entity:<key>; a counterparty group key "
                         "identity:party:<id> from analyze_financial_transactions also works. Never a printed name.")
    party_b: str = Field(..., description="The other side, in the same form.")
    start_date: date | None = None
    end_date: date | None = None
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=100)


class LeadsArgs(BaseModel):
    matter_id: str | None = Field(None, description="The matter's id; omit when the case has one matter.")
    status: Literal["open", "explained", "unexplained", "needs_record"] | None = None
    schedule: bool = Field(False, description="True: the schedule of payments marked unexplained, each sum counted "
                                              "once, with its total.")
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=100)


class JudgementCallsArgs(BaseModel):
    subject: str | None = Field(None, description="payment:<id>, statement:<source_document_id>, period:<id> or "
                                "account:<id>; omit for the whole case.")
    status: Literal["open", "confirmed", "corrected"] | None = None
    rule: str | None = Field(None, description="A rule_id, from an earlier result.")
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=100)


class TradesArgs(BaseModel):
    kind: Literal["trade", "holding"] = Field("trade", description="trade: each security bought, sold or lent "
                                              "(repo); holding: each printed position at a date.")
    instrument: str | None = Field(None, description="Part of the instrument as printed (issuer and series), e.g. "
                                   "BONDESF or CETES 251002.")
    account_id: str | None = None
    side: Literal["buy", "sell", "repo", "repo_start", "repo_maturity", "other"] | None = None
    date_from: str | None = Field(None, description="YYYY-MM-DD; trade date, else settlement, else as-of date.")
    date_to: str | None = None
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=100)


class DecisionsArgs(BaseModel):
    subject: str | None = Field(None, description="payment:<id>, statement:<source_document_id>, period:<id> or "
                                "account:<id>; omit for every decision of the case, with counts by decision and by "
                                "who decided.")
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=100)


class StatementContinuityArgs(BaseModel):
    account: str = Field(..., description="An account id (from get_financial_coverage), optionally account:<id>.")
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)


class AccountMentionsArgs(BaseModel):
    search: str = Field("", max_length=200)
    show: Literal["missing", "all"] = "missing"
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=100)


class ConnectedPaymentsArgs(BaseModel):
    payment: str = Field(..., min_length=1, max_length=100, description="The payment's id or its reference (ref_id).")
    mode: Literal["connected", "onward", "search"] = "connected"
    search: str = Field("", max_length=300)
    offset: int = Field(0, ge=0)
    limit: int = Field(25, ge=1, le=100)


class FinancialScopeArgs(BaseModel):
    account_ids: list[uuid.UUID] | None = Field(None, max_length=200)
    account_holders: list[str] | None = Field(None, max_length=200)
    start_date: date | None = None
    end_date: date | None = None
    currency: str | None = Field(None, pattern=r"^[A-Z]{3}$", description=(
        "Three-letter code such as USD. Required with minimum_minor or maximum_minor."))
    source_document_id: uuid.UUID | None = None
    population: Literal["working", "verified"] = Field(
        "working", description="Working includes usable imported payments; verified applies the narrower proof-class policy. Neither includes rejected, superseded or quarantined payments."
    )


class FinancialPageArgs(FinancialScopeArgs):
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=100)
    expected_revision: str | None = Field(
        None, description="Use the previous response revision for subsequent pages of the same query. A changed ledger requires restarting the analysis."
    )
    expected_ledger_revision: str | None = Field(
        None, description="Use ledger_revision to require the same saved dataset across related groupings with the same account/date scope."
    )


class FinancialQueryArgs(FinancialPageArgs):
    categories: list[str] | None = Field(None, max_length=100)
    direction: Literal["credit", "debit"] | None = None
    search: str = Field("", max_length=256, description=(
        "Words to find in the payment text. By default every word must appear, in any order (search_mode terms); a "
        "quoted phrase is kept whole."))
    search_mode: Literal["terms", "text", "boolean"] = Field("terms", description=(
        "terms: every word must appear, any order. text: the whole text as one phrase. boolean: AND, OR, NOT, "
        "brackets, quoted phrases and field:term (from, to, category, description, reference, account), e.g. "
        "rent AND (bay OR garage) NOT refund."))
    minimum_minor: str | None = Field(None, pattern=r"^(0|[1-9][0-9]{0,18})$", description=(
        "Smallest amount in minor units (65000 is 650.00). An amount range needs currency as well, e.g. USD."))
    maximum_minor: str | None = Field(None, pattern=r"^(0|[1-9][0-9]{0,18})$", description=(
        "Largest amount in minor units (65000 is 650.00). An amount range needs currency as well, e.g. USD."))


class FinancialArgs(FinancialQueryArgs):
    exact: bool = Field(False, description=(
        "false (default): search finds rows by meaning and by loose words (other forms of a word and the "
        "abbreviations statements print, such as CHK, DEP, BR, PMT, TFR), best first; it is not a filter and gives "
        "no totals, and exact_words gives the totals of the rows holding every word as written. true: only rows "
        "holding every word as written (search_mode), with complete totals."))
    records: Literal["transactions", "excluded", "incomplete"] = "transactions"
    entity_keys: list[str] | None = Field(None, max_length=200,
        description="Graph keys apply only to intelligence mode. For imported payments use ledger account_ids from coverage.")
    mode: Literal["transactions", "intelligence"] = "transactions"


class FinancialAnalysisArgs(FinancialQueryArgs):
    group_by: Literal["account", "month", "counterparty", "category"] = "account"


class FinancialArgsMany(FinancialArgs):
    searches: list[str] | None = Field(None, max_length=MAX_MANY, description=(
        "Several search texts in one call, each read as its own query with the other filters, e.g. "
        "['SECURE TITLE', 'CLANA']; the result lists each search's page and totals apart."))


class FinancialAnalysisArgsMany(FinancialQueryArgs):
    group_by: Literal["account", "month", "counterparty", "category", "counterparty_month"] = Field(
        "account", description="counterparty_month: totals per counterparty for each month.")


def _map_place_text(location: dict[str, Any]) -> str:
    return " ".join(str(location.get(k) or "") for k in ("name", "location_name", "location_formatted",
                                                           "geocoding_formatted_address")).casefold()


def _map_countries(locations: list[dict[str, Any]]) -> dict[str, int]:
    """Mapped places per country, read as the last part of each formatted address (most first)."""
    counts: dict[str, int] = {}
    for location in locations:
        address = str(location.get("geocoding_formatted_address") or location.get("location_formatted") or "").strip()
        country = address.rsplit(",", 1)[-1].strip() if address else ""
        if country and not any(ch.isdigit() for ch in country):
            counts[country] = counts.get(country, 0) + 1
        else:
            counts["(no country in the address)"] = counts.get("(no country in the address)", 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


class MapArgs(BaseModel):
    entity_types: list[str] | None = None
    entity_keys: list[str] | None = None
    place: str | None = Field(None, description="Only places whose name or address contains this text, e.g. a country "
                              "or town ('Spain', 'Galway'); total then counts every match.")
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0)


class PhoneFindPeopleArgs(BaseModel):
    query: str = Field(..., description="A name, phone number, email or app id to look for on the case's phones.")
    limit: int = Field(20, ge=1, le=100)


class PhoneMessagesArgs(BaseModel):
    people: list[str] = Field(default_factory=list, description=(
        "Identity keys from phone_find_people, or names, numbers or addresses. Empty for everyone."))
    mode: Literal["between", "any"] = Field("between", description=(
        "between: only messages and calls among these people; any: involving any of them."))
    start: str | None = Field(None, description="First day (YYYY-MM-DD) or instant (ISO 8601), inclusive.")
    end: str | None = Field(None, description="Last day (YYYY-MM-DD, inclusive) or instant (ISO 8601).")
    phones: list[str] = Field(default_factory=list, description="Phone labels such as C5; empty for every phone.")
    kinds: list[Literal["message", "call", "email"]] = Field(default_factory=list)
    search: str | None = Field(None, description="Words the message must contain (folded as Search folds).")
    include_groups: bool = Field(False, description=(
        "With mode between: count the group chats the people share as well (direct messages only otherwise). "
        "Mode any always includes group messages the people are party to."))
    offset: int = Field(0, ge=0)
    limit: int = Field(40, ge=1, le=100)


class PhonePersonArgs(BaseModel):
    person: str = Field(..., description="An identity key, name, number or address.")


class PhonePlacesArgs(BaseModel):
    start: str | None = None
    end: str | None = None
    phones: list[str] = Field(default_factory=list)
    offset: int = Field(0, ge=0)
    limit: int = Field(40, ge=1, le=100)


class PhoneMoneyArgs(BaseModel):
    outcome: Literal["corroborated", "near_amount", "several_candidates", "contradicted", "unresolved",
                     "not_tested"] | None = None
    offset: int = Field(0, ge=0)
    limit: int = Field(40, ge=1, le=100)


class PhonePageArgs(BaseModel):
    offset: int = Field(0, ge=0)
    limit: int = Field(40, ge=1, le=100)


def _match_tools(context):
    from services.agent.match_tools import make_match_tools
    return make_match_tools(context)


def _cross_case_tools(context):
    from services.agent.all_cases import make_cross_case_tools
    return make_cross_case_tools(context)


def _phone_cross_tools():
    from services.agent.phone_cross_tools import TOOLS
    return TOOLS


class PhoneRecordArgs(BaseModel):
    record: str = Field(..., description="A record id or rec:// link from a phone tool result.")


class ResultPageArgs(BaseModel):
    result_id: str = Field(..., description="The result_id named in a _paging note or a digest.")
    path: list[str | int] | None = Field(None, description="The path named in the _paging note, e.g. [\"data\", "
                                         "\"rows\"]. Leave out to read the whole result again (a digest).")
    offset: int = Field(0, ge=0, description="The offset named in next_page: items for a list, characters for a text value.")


class WorkingNote(BaseModel):
    fact: str = Field(..., description="One fact in plain words, as the answer would state it.")
    cite: str | None = Field(None, description="The citation it rests on, copied from the result (rec://, txn://, "
                             "doc:// or a page link).")
    result_id: str | None = Field(None, description="The result_id the fact came from.")


class WorkingNotesArgs(BaseModel):
    facts: list[WorkingNote] = Field(..., min_length=1, max_length=20)


class DeepMark(BaseModel):
    item: str = Field(..., description="The checklist item id.")
    status: Literal["done", "not_done", "in_progress"] = Field(...)
    units: list[str] = Field(default_factory=list, description="The phones, accounts or windows covered, by their "
                             "labels. An item with units is done only when every unit is named.")
    reason: str | None = Field(None, description="Required for not_done: why it could not be done.")


class DeepMarksArgs(BaseModel):
    updates: list[DeepMark] = Field(..., min_length=1, max_length=20)


class DeepNote(BaseModel):
    item: str | None = Field(None, description="The checklist item id the finding belongs to.")
    fact: str = Field(..., description="One finding, in plain words, with who, which phone and when.")
    cite: str = Field(..., description="The citation link the result carried (rec://, txn://, doc://, a page link).")


class DeepNotesArgs(BaseModel):
    notes: list[DeepNote] = Field(..., min_length=1, max_length=30)


class DeepNotebookReadArgs(BaseModel):
    item: str | None = Field(None, description="Only this checklist item's notes.")
    offset: int = Field(0, ge=0)


class StatementToCheck(BaseModel):
    claim: str = Field(..., description="The statement in plain words: one claim, one version of events, or one line "
                       "of a witness's account.")
    people: list[str] = Field(default_factory=list, max_length=6, description="People or companies it names.")
    terms: list[str] = Field(default_factory=list, max_length=8, description="Words, numbers or places to search "
                             "for: an amount, an account ending, an address, an app, a code word.")
    document_queries: list[str] = Field(default_factory=list, max_length=4, description="Questions to search the "
                                        "documents by meaning, e.g. 'who rented the storage unit'.")
    start: str | None = Field(None, description="Start of the period it is about, YYYY-MM-DD.")
    end: str | None = Field(None, description="End of the period it is about, YYYY-MM-DD.")
    about_place: bool = Field(False, description="True when it turns on where someone or something was.")


class CheckStatementsArgs(BaseModel):
    statements: list[StatementToCheck] = Field(..., min_length=1, max_length=8)


class GraphArtifactArgs(BaseModel):
    node_keys: list[str] = Field(default_factory=list)
    title: str | None = None
    depth: int = Field(0, ge=0, le=3)
    mode: Literal[
        "selected_subgraph",
        "entity_neighborhood",
        "transaction_only",
        "transactions_plus_accounts",
        "transaction_flow",
        "shortest_paths",
    ] = "selected_subgraph"
    node_types: list[str] | None = None
    relationship_types: list[str] | None = None
    query: str | None = Field(
        default=None,
        description=(
            "Optional read-only Cypher that returns graph data or key columns. Prefer returning node keys and "
            "source_key/target_key/relationship_type columns, or nodes/relationships arrays. Must include $case_id."
        ),
    )
    params: dict[str, Any] = Field(default_factory=dict)
    source_result_ids: list[str] = Field(
        default_factory=list,
        max_length=12,
        description=(
            "Result IDs from prior tools whose rows contain graph keys or graph-shaped data. "
            "Use this after run_readonly_cypher or search tools find the nodes that belong in the graph."
        ),
    )
    max_nodes: int = Field(75, ge=1, le=250)
    max_relationships: int = Field(200, ge=0, le=500)
    include_bridge_nodes: bool = True


class TableArtifactArgs(BaseModel):
    title: str | None = None
    query: str = Field(..., min_length=1, description="Read-only Cypher that returns table rows and includes $case_id.")
    params: dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(50, ge=1, le=200)


class TableColumnArgs(BaseModel):
    key: str = Field(..., min_length=1, max_length=MAX_DIRECT_TABLE_KEY_CHARS)
    label: str | None = Field(default=None, max_length=120)


class DirectTableArtifactArgs(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    columns: list[TableColumnArgs] = Field(
        default_factory=list,
        max_length=MAX_DIRECT_TABLE_COLUMNS,
        description="Optional display columns. Missing row keys are appended after these columns.",
    )
    rows: list[dict[str, Any]] = Field(
        ...,
        min_length=1,
        max_length=MAX_DIRECT_TABLE_ROWS,
        description="Rows synthesized from prior tool evidence. Values must be strings, numbers, booleans, or null.",
    )
    source_result_ids: list[str] = Field(
        default_factory=list,
        max_length=20,
        description="Optional result_id values for tool results that support this table.",
    )
    notes: str | None = Field(default=None, max_length=1000)


class ChartSeriesArgs(BaseModel):
    key: str = Field(..., min_length=1, max_length=MAX_DIRECT_TABLE_KEY_CHARS)
    label: str | None = Field(default=None, max_length=120)
    color: str | None = Field(
        default=None,
        max_length=32,
        description="Optional CSS color for this series, for example #6366F1.",
    )
    stack: str | None = Field(default=None, max_length=80)


class ChartArtifactArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=140)
    chart_type: ChartType = Field(
        ...,
        description="Chart shape: bar, stacked_bar, line, area, pie, donut, or scatter.",
    )
    rows: list[dict[str, Any]] = Field(
        ...,
        min_length=1,
        max_length=MAX_CHART_ROWS,
        description="Chart source rows synthesized from prior tool evidence. Values must be scalar.",
    )
    x_key: str | None = Field(
        default=None,
        max_length=MAX_DIRECT_TABLE_KEY_CHARS,
        description="X-axis/category key for bar, stacked_bar, line, area, and scatter charts.",
    )
    y_keys: list[str] = Field(
        default_factory=list,
        max_length=MAX_CHART_SERIES,
        description="Numeric value keys for bar, stacked_bar, line, area, and scatter charts.",
    )
    category_key: str | None = Field(
        default=None,
        max_length=MAX_DIRECT_TABLE_KEY_CHARS,
        description="Category label key for pie or donut charts.",
    )
    value_key: str | None = Field(
        default=None,
        max_length=MAX_DIRECT_TABLE_KEY_CHARS,
        description="Numeric value key for pie or donut charts.",
    )
    series: list[ChartSeriesArgs] = Field(
        default_factory=list,
        max_length=MAX_CHART_SERIES,
        description="Optional display labels/colors for numeric series.",
    )
    x_label: str | None = Field(default=None, max_length=120)
    y_label: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=1000)
    source_result_ids: list[str] = Field(default_factory=list, max_length=20)


class ReportEmbedArgs(BaseModel):
    artifact_id: str = Field(..., min_length=1)
    caption: str | None = Field(default=None, max_length=300)


class ReportSectionArgs(BaseModel):
    id: str | None = None
    heading: str = Field(..., min_length=1, max_length=160)
    content: str = Field(..., min_length=1, max_length=1000000)
    level: int = Field(2, ge=1, le=6)
    embeds: list[ReportEmbedArgs] = Field(default_factory=list)


class ReportArtifactArgs(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    purpose: str = Field(..., min_length=1, max_length=1000)
    report_scope: str = Field(
        ...,
        min_length=1,
        max_length=1500,
        description="Clear statement of what the user asked to include and the report boundary.",
    )
    included_items: list[str] = Field(
        ...,
        min_length=1,
        description="Specific topics, evidence groups, questions, or headings included in the report.",
    )
    audience: str | None = Field(default=None, max_length=300)
    sections: list[ReportSectionArgs] = Field(..., min_length=1)
    source_result_ids: list[str] = Field(default_factory=list, max_length=30)
    open_questions: list[str] = Field(default_factory=list, max_length=20)
    revision_note: str | None = Field(default=None, max_length=1000)


class MapArtifactArgs(BaseModel):
    title: str | None = None
    entity_keys: list[str] = Field(default_factory=list)
    entity_types: list[str] | None = None
    limit: int = Field(100, ge=1, le=200)
    include_phone_points: bool = Field(False, description=(
        "Put the phones' recorded location points on the map too (up to 100, in the phone window). Without it the "
        "map says the phone points are left out."))
    phone_start: str | None = Field(None, description="First day (YYYY-MM-DD) or instant of the phone points.")
    phone_end: str | None = Field(None, description="Last day (YYYY-MM-DD, inclusive) or instant of the phone points.")
    phones: list[str] = Field(default_factory=list, description="Phone labels such as C5; empty for every phone.")


class CaseworkArgs(BaseModel):
    kinds: list[Literal["note", "finding", "theory"]] = Field(default_factory=list, description=(
        "Which casework entries; empty for notes, findings and theories."))
    search: str | None = Field(None, description="Words the title or body must contain.")
    tag: str | None = Field(None, description=(
        "Only entries carrying this tag. Financial casework is tagged: financial-observation (an observation), "
        "financial-entry-finding (a financial finding), financial-question (a question), financial-open or "
        "financial-complete (its state), financial-report (a saved report)."))
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=50)


class DossierArgs(BaseModel):
    dossier: str = Field(..., description="A dossier id, or the name of the person or subject it is about.")


class EvidenceFilesArgs(BaseModel):
    state: Literal["unprocessed", "processing", "processed", "failed"] | None = Field(None, description=(
        "Only files in this processing state; omit for every file. Counts by state always cover every file."))
    name: str | None = Field(None, description="Part of the file name.")
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=50)


class InterviewsArgs(BaseModel):
    dossier: str | None = Field(None, description="A dossier id or name; omit for every interview in the case.")
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=50)


class TranscriptArgs(BaseModel):
    evidence: str = Field(..., description="The recording's evidence_file_id (or its exact file name).")
    offset: int = Field(0, ge=0, description="Character offset, from next_offset.")


class ListDossiersArgs(BaseModel):
    search: str | None = Field(None, description="Words the dossier's name or summary must contain.")
    include_archived: bool = False
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=50)


class TheoryArgs(BaseModel):
    theory: str = Field(..., description="The theory's id, or words of its title.")


class SignificantLayerArgs(BaseModel):
    search: str | None = Field(None, description="Part of an item's name.")
    offset: int = Field(0, ge=0)
    limit: int = Field(50, ge=1, le=50)


class ReportsArgs(BaseModel):
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=50)


def _lookup_entity_names_and_kinds(case_id: str, keys: list[str]) -> dict[str, dict[str, Any]]:
    """key -> {name, type} for graph entities of this case (read-only session)."""
    clean_keys = [key for key in dict.fromkeys(keys) if key]
    if not clean_keys:
        return {}
    with driver.session(default_access_mode=READ_ACCESS) as session:
        rows = session.run(
            """
            MATCH (n)
            WHERE n.case_id = $case_id AND n.key IN $keys
            RETURN n.key AS key,
                   coalesce(n.name, properties(n)['display_name'], properties(n)['full_name'], properties(n)['title'], n.key) AS name,
                   [l IN labels(n) WHERE l <> 'Entity'][0] AS type
            """,
            case_id=case_id,
            keys=clean_keys,
        )
        return {str(row["key"]): {"name": str(row["name"]), "type": row["type"]} for row in rows if row.get("key")}


def _artifact(artifact_type: str, title: str, data: dict[str, Any], metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    from services.agent.deliverables import new_artifact
    return new_artifact(artifact_type, title, to_jsonable(data), metadata=to_jsonable(metadata or {}))


def _graph_counts(graph: dict[str, Any]) -> str:
    return f"{len(graph.get('nodes') or [])} nodes and {len(graph.get('links') or [])} relationships"


def _compact_node(node: dict[str, Any]) -> dict[str, Any]:
    props = node.get("properties") if isinstance(node.get("properties"), dict) else {}
    key = node.get("key") or props.get("key") or node.get("id")
    return {
        "id": node.get("id") or key,
        "key": key,
        "name": node.get("name") or props.get("name") or key,
        "type": node.get("type") or props.get("type"),
        "summary": truncate_text(node.get("summary") or props.get("summary"), 500),
        "date": node.get("date") or props.get("date"),
        "amount": node.get("amount") or props.get("amount"),
    }


def _compact_link(link: dict[str, Any]) -> dict[str, Any]:
    props = link.get("properties") if isinstance(link.get("properties"), dict) else {}
    compact_props = {
        key: truncate_text(props.get(key), 300)
        for key in ("detail", "date", "amount", "currency", "confidence")
        if props.get(key) is not None
    }
    source_files = props.get("source_files")
    if isinstance(source_files, list):
        compact_props["source_files"] = source_files[:5]
    return {
        "source": link.get("source"),
        "target": link.get("target"),
        "type": link.get("type"),
        "properties": compact_props,
    }


def _compact_graph(graph: dict[str, Any]) -> dict[str, Any]:
    return {
        "nodes": [_compact_node(node) for node in as_dict_list(graph.get("nodes"))],
        "links": [_compact_link(link) for link in as_dict_list(graph.get("links"))],
    }


def as_dict_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _filter_transactions(
    transactions: list[dict[str, Any]],
    *,
    entity_keys: list[str] | None,
    limit: int,
) -> list[dict[str, Any]]:
    keys = set(entity_keys or [])
    filtered: list[dict[str, Any]] = []
    for tx in transactions:
        if keys:
            from_entity = tx.get("from_entity") or {}
            to_entity = tx.get("to_entity") or {}
            if tx.get("key") not in keys and from_entity.get("key") not in keys and to_entity.get("key") not in keys:
                continue
        filtered.append(tx)
        if len(filtered) >= limit:
            break
    return filtered


def _columns_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    keys: list[str] = []
    for row in rows:
        for key in row.keys():
            if key not in keys:
                keys.append(key)
    return [{"key": key, "label": key.replace("_", " ").title()} for key in keys]


def _is_table_scalar(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int)):
        return True
    return isinstance(value, float) and value == value and value not in (float("inf"), float("-inf"))


def _complete_text(value: str, limit: int, label: str) -> str:
    if len(value) > limit:
        raise ValueError(f"{label} exceeds {limit} characters. Shorten it explicitly or use a companion report; nothing was truncated.")
    return value


def _normalize_direct_table(
    *,
    rows: list[dict[str, Any]],
    columns: list[TableColumnArgs],
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    if not rows:
        raise ValueError("At least one table row is required.")
    if len(rows) > MAX_DIRECT_TABLE_ROWS:
        raise ValueError(f"Direct table artifacts are limited to {MAX_DIRECT_TABLE_ROWS} rows.")

    ordered_keys: list[str] = []
    column_labels: dict[str, str] = {}
    for column in columns:
        raw_key = column.key if isinstance(column, TableColumnArgs) else column.get("key")
        raw_label = column.label if isinstance(column, TableColumnArgs) else column.get("label")
        key = _complete_text(str(raw_key).strip(), MAX_DIRECT_TABLE_KEY_CHARS, "Column key")
        if not key:
            raise ValueError("Table column keys cannot be blank.")
        if key not in ordered_keys:
            ordered_keys.append(key)
        column_labels[key] = _complete_text(raw_label or key.replace("_", " ").title(), 120, "Column label")

    normalized_rows: list[dict[str, Any]] = []
    for row_index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Table row {row_index} must be an object.")
        normalized: dict[str, Any] = {}
        for raw_key, raw_value in row.items():
            key = _complete_text(str(raw_key).strip(), MAX_DIRECT_TABLE_KEY_CHARS, "Column key")
            if not key:
                raise ValueError(f"Table row {row_index} contains a blank column key.")
            if not _is_table_scalar(raw_value):
                raise ValueError(
                    f"Table row {row_index}, column '{key}' has a non-scalar value. "
                    "Use strings, numbers, booleans, or null only."
                )
            if key not in ordered_keys:
                ordered_keys.append(key)
            if isinstance(raw_value, str):
                normalized[key] = _complete_text(raw_value, MAX_DIRECT_TABLE_CELL_CHARS, "Table cell")
            else:
                normalized[key] = raw_value
        normalized_rows.append(normalized)

    if len(ordered_keys) > MAX_DIRECT_TABLE_COLUMNS:
        raise ValueError(f"Direct table artifacts are limited to {MAX_DIRECT_TABLE_COLUMNS} columns.")

    normalized_columns = [
        {
            "key": key,
            "label": column_labels.get(key) or key.replace("_", " ").title(),
        }
        for key in ordered_keys
    ]
    return normalized_columns, normalized_rows


def _normalize_chart_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    if not rows:
        raise ValueError("At least one chart row is required.")
    if len(rows) > MAX_CHART_ROWS:
        raise ValueError(f"Chart artifacts are limited to {MAX_CHART_ROWS} rows.")

    ordered_keys: list[str] = []
    normalized_rows: list[dict[str, Any]] = []
    for row_index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Chart row {row_index} must be an object.")
        normalized: dict[str, Any] = {}
        for raw_key, raw_value in row.items():
            key = _complete_text(str(raw_key).strip(), MAX_DIRECT_TABLE_KEY_CHARS, "Column key")
            if not key:
                raise ValueError(f"Chart row {row_index} contains a blank column key.")
            if not _is_table_scalar(raw_value):
                raise ValueError(
                    f"Chart row {row_index}, column '{key}' has a non-scalar value. "
                    "Use strings, numbers, booleans, or null only."
                )
            if key not in ordered_keys:
                ordered_keys.append(key)
            normalized[key] = _complete_text(raw_value, MAX_CHART_CELL_CHARS, "Chart cell") if isinstance(raw_value, str) else raw_value
        normalized_rows.append(normalized)

    if len(ordered_keys) > MAX_DIRECT_TABLE_COLUMNS:
        raise ValueError(f"Chart artifacts are limited to {MAX_DIRECT_TABLE_COLUMNS} columns.")

    return [{"key": key, "label": key.replace("_", " ").title()} for key in ordered_keys], normalized_rows


def _as_finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value.replace(",", "").strip())
        except ValueError:
            return None
    else:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _chart_numeric_keys(rows: list[dict[str, Any]]) -> list[str]:
    keys: list[str] = []
    for row in rows:
        for key, value in row.items():
            if _as_finite_number(value) is not None and key not in keys:
                keys.append(key)
    return keys


def _chart_category_keys(rows: list[dict[str, Any]], numeric_keys: list[str]) -> list[str]:
    numeric = set(numeric_keys)
    keys: list[str] = []
    for row in rows:
        for key, value in row.items():
            if key in numeric:
                continue
            if value is not None and str(value).strip() and key not in keys:
                keys.append(key)
    return keys


def _normalize_chart_artifact(
    *,
    chart_type: ChartType,
    rows: list[dict[str, Any]],
    x_key: str | None,
    y_keys: list[str] | None,
    category_key: str | None,
    value_key: str | None,
    series: list[ChartSeriesArgs] | None,
) -> dict[str, Any]:
    columns, normalized_rows = _normalize_chart_rows(rows)
    numeric_keys = _chart_numeric_keys(normalized_rows)
    category_keys = _chart_category_keys(normalized_rows, numeric_keys)
    available_keys = {column["key"] for column in columns}
    clean_series = [
        {
            "key": truncate_text(item.key, MAX_DIRECT_TABLE_KEY_CHARS),
            "label": truncate_text(item.label or item.key.replace("_", " ").title(), 120),
            "color": truncate_text(item.color, 32) if item.color else None,
            "stack": truncate_text(item.stack, 80) if item.stack else None,
        }
        for item in (series or [])
    ]
    series_by_key = {item["key"]: item for item in clean_series}

    if chart_type in {"pie", "donut"}:
        selected_category = truncate_text(category_key, MAX_DIRECT_TABLE_KEY_CHARS) if category_key else (category_keys[0] if category_keys else None)
        selected_value = truncate_text(value_key, MAX_DIRECT_TABLE_KEY_CHARS) if value_key else (numeric_keys[0] if numeric_keys else None)
        if not selected_category or selected_category not in available_keys:
            raise ValueError("Pie and donut charts need a valid category_key.")
        if not selected_value or selected_value not in available_keys:
            raise ValueError("Pie and donut charts need a valid numeric value_key.")
        if selected_value not in numeric_keys:
            raise ValueError(f"Chart value_key '{selected_value}' must contain numeric values.")
        return {
            "rows": normalized_rows,
            "columns": columns,
            "category_key": selected_category,
            "value_key": selected_value,
            "x_key": "",
            "y_keys": [selected_value],
            "series": [
                series_by_key.get(selected_value)
                or {"key": selected_value, "label": selected_value.replace("_", " ").title(), "color": None, "stack": None}
            ],
        }

    selected_x = truncate_text(x_key, MAX_DIRECT_TABLE_KEY_CHARS) if x_key else (category_keys[0] if category_keys else (columns[0]["key"] if columns else None))
    if not selected_x or selected_x not in available_keys:
        raise ValueError("Chart needs a valid x_key.")
    if chart_type == "scatter" and selected_x not in numeric_keys:
        raise ValueError("Scatter charts need a numeric x_key.")

    requested_y = [
        truncate_text(key, MAX_DIRECT_TABLE_KEY_CHARS)
        for key in (y_keys or [])
        if str(key).strip()
    ]
    selected_y = [key for key in requested_y if key in available_keys]
    if not selected_y:
        selected_y = [key for key in numeric_keys if key != selected_x][:MAX_CHART_SERIES]
    if not selected_y:
        raise ValueError("Chart needs at least one numeric y_key.")

    non_numeric = [key for key in selected_y if key not in numeric_keys]
    if non_numeric:
        raise ValueError(f"Chart y_keys must contain numeric values: {', '.join(non_numeric)}")

    return {
        "rows": normalized_rows,
        "columns": columns,
        "x_key": selected_x,
        "y_keys": selected_y[:MAX_CHART_SERIES],
        "category_key": "",
        "value_key": "",
        "series": [
            series_by_key.get(key)
            or {"key": key, "label": key.replace("_", " ").title(), "color": None, "stack": "total" if chart_type == "stacked_bar" else None}
            for key in selected_y[:MAX_CHART_SERIES]
        ],
    }


def _snapshot_report_embed(context: AgentToolContext, embed: ReportEmbedArgs) -> dict[str, Any]:
    artifact = context.artifact_store.get(str(embed.artifact_id))
    if not artifact:
        return {
            "artifact_id": embed.artifact_id,
            "caption": embed.caption,
            "available": False,
            "type": "unknown",
            "title": "Referenced artifact",
            "data": {},
        }

    artifact_type = str(artifact.get("type") or "unknown")
    if artifact_type not in {"graph", "table", "chart", "map", "matrix", "timeline", "diagram", "workbook", "presentation", "interactive"}:
        return {
            "artifact_id": embed.artifact_id,
            "caption": embed.caption,
            "available": False,
            "type": artifact_type,
            "title": str(artifact.get("title") or "Referenced artifact"),
            "data": {},
            "reason": "This artifact type cannot be embedded in reports.",
        }

    return {
        "artifact_id": str(artifact.get("id") or embed.artifact_id),
        "caption": embed.caption,
        "available": True,
        "type": artifact_type,
        "title": str(artifact.get("title") or "Embedded artifact"),
        # Embed the complete immutable revision. Paging applies to model messages, never saved content.
        "data": to_jsonable(artifact.get("data") or {}),
        "metadata": to_jsonable(artifact.get("metadata") or {}),
    }


def _normalize_report_sections(
    context: AgentToolContext,
    sections: list[ReportSectionArgs],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    normalized_sections: list[dict[str, Any]] = []
    embedded_artifacts: list[dict[str, Any]] = []
    seen_embed_ids: set[str] = set()

    for index, section in enumerate(sections, start=1):
        section_id = section.id or f"section-{index}"
        section_embeds: list[dict[str, Any]] = []
        for embed in section.embeds:
            snapshot = _snapshot_report_embed(context, embed)
            snapshot["section_id"] = section_id
            section_embeds.append(snapshot)
            artifact_id = str(snapshot.get("artifact_id") or "")
            if artifact_id and artifact_id not in seen_embed_ids:
                seen_embed_ids.add(artifact_id)
                embedded_artifacts.append(snapshot)

        normalized_sections.append(
            {
                "id": section_id,
                "heading": truncate_text(section.heading, 160),
                "content": link_document_citations(section.content),
                "level": max(1, min(int(section.level or 2), 6)),
                "embeds": section_embeds,
            }
        )

    return normalized_sections, embedded_artifacts


def _is_blank_display_value(value: Any) -> bool:
    if value is None:
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {
        "null",
        "none",
        "n/a",
        "unknown",
        "(no name)",
        "(no display_name)",
    }


def _preview_schema_value(value: Any) -> Any:
    safe = to_jsonable(value)
    if isinstance(safe, str):
        return truncate_text(safe, 120)
    if isinstance(safe, int | float | bool) or safe is None:
        return safe
    if isinstance(safe, list):
        return [_preview_schema_value(item) for item in safe[:3]]
    if isinstance(safe, dict):
        return {
            str(key): _preview_schema_value(item)
            for key, item in list(safe.items())[:5]
        }
    return truncate_text(str(safe), 120)


def _append_sample(samples: list[Any], value: Any, limit: int) -> None:
    if value is None or len(samples) >= limit:
        return
    preview = _preview_schema_value(value)
    if all(existing != preview for existing in samples):
        samples.append(preview)


def _schema_properties(
    counts: list[dict[str, Any]],
    samples: list[dict[str, Any]],
    *,
    group_key: str,
    sample_limit: int,
) -> dict[str, dict[str, dict[str, Any]]]:
    grouped: dict[str, dict[str, dict[str, Any]]] = {}
    for row in counts:
        group = str(row.get(group_key) or "")
        if not group:
            continue
        props: dict[str, dict[str, Any]] = {}
        for prop in as_dict_list(row.get("properties")):
            name = str(prop.get("key") or "")
            if not name:
                continue
            props[name] = {
                "present_count": int(prop.get("present_count") or 0),
                "sample_values": [],
            }
        grouped[group] = props

    for row in samples:
        group = str(row.get(group_key) or "")
        props = grouped.setdefault(group, {})
        for sample in as_dict_list(row.get("samples")):
            for key, value in sample.items():
                if value is None:
                    continue
                prop = props.setdefault(key, {"present_count": 0, "sample_values": []})
                _append_sample(prop["sample_values"], value, sample_limit)

    return grouped


def _inspect_graph_schema(
    case_id: str,
    *,
    labels: list[str] | None = None,
    relationship_types: list[str] | None = None,
    sample_limit: int = 3,
) -> dict[str, Any]:
    clean_labels = [label for label in dict.fromkeys(labels or []) if label]
    clean_relationships = [rel for rel in dict.fromkeys(relationship_types or []) if rel]
    safe_sample_limit = max(1, min(int(sample_limit or 3), 8))

    with driver.session(default_access_mode=READ_ACCESS) as session:
        label_counts = [
            dict(row)
            for row in session.run(
                """
                MATCH (n)
                WHERE n.case_id = $case_id
                UNWIND labels(n) AS label
                WITH label, n
                WHERE size($labels) = 0 OR label IN $labels
                WITH label, count(n) AS node_count
                RETURN label, node_count
                ORDER BY node_count DESC, label ASC
                """,
                case_id=case_id,
                labels=clean_labels,
            )
        ]
        label_property_counts = [
            dict(row)
            for row in session.run(
                """
                MATCH (n)
                WHERE n.case_id = $case_id
                UNWIND labels(n) AS label
                WITH label, n
                WHERE size($labels) = 0 OR label IN $labels
                UNWIND keys(n) AS property
                WITH label, property, count(n) AS present_count
                RETURN label, collect({key: property, present_count: present_count}) AS properties
                ORDER BY label ASC
                """,
                case_id=case_id,
                labels=clean_labels,
            )
        ]
        label_samples = [
            dict(row)
            for row in session.run(
                """
                MATCH (n)
                WHERE n.case_id = $case_id
                UNWIND labels(n) AS label
                WITH DISTINCT label
                WHERE size($labels) = 0 OR label IN $labels
                CALL (label) {
                  MATCH (n)
                  WHERE n.case_id = $case_id AND label IN labels(n)
                  WITH n
                  ORDER BY coalesce(n.name, properties(n)['display_name'], properties(n)['full_name'], properties(n)['title'], n.key, '')
                  RETURN properties(n) AS sample
                  LIMIT $sample_limit
                }
                RETURN label, collect(sample) AS samples
                ORDER BY label ASC
                """,
                case_id=case_id,
                labels=clean_labels,
                sample_limit=safe_sample_limit,
            )
        ]
        relationship_counts = [
            dict(row)
            for row in session.run(
                """
                MATCH ()-[r]->()
                WHERE r.case_id = $case_id
                WITH type(r) AS relationship_type, r
                WHERE size($relationship_types) = 0 OR relationship_type IN $relationship_types
                WITH relationship_type, count(r) AS relationship_count
                RETURN relationship_type, relationship_count
                ORDER BY relationship_count DESC, relationship_type ASC
                """,
                case_id=case_id,
                relationship_types=clean_relationships,
            )
        ]
        relationship_property_counts = [
            dict(row)
            for row in session.run(
                """
                MATCH ()-[r]->()
                WHERE r.case_id = $case_id
                WITH type(r) AS relationship_type, r
                WHERE size($relationship_types) = 0 OR relationship_type IN $relationship_types
                UNWIND keys(r) AS property
                WITH relationship_type, property, count(r) AS present_count
                RETURN relationship_type, collect({key: property, present_count: present_count}) AS properties
                ORDER BY relationship_type ASC
                """,
                case_id=case_id,
                relationship_types=clean_relationships,
            )
        ]
        relationship_samples = [
            dict(row)
            for row in session.run(
                """
                MATCH ()-[r]->()
                WHERE r.case_id = $case_id
                WITH DISTINCT type(r) AS relationship_type
                WHERE size($relationship_types) = 0 OR relationship_type IN $relationship_types
                CALL (relationship_type) {
                  MATCH ()-[r]->()
                  WHERE r.case_id = $case_id AND type(r) = relationship_type
                  RETURN properties(r) AS sample
                  LIMIT $sample_limit
                }
                RETURN relationship_type, collect(sample) AS samples
                ORDER BY relationship_type ASC
                """,
                case_id=case_id,
                relationship_types=clean_relationships,
                sample_limit=safe_sample_limit,
            )
        ]

    label_props = _schema_properties(
        label_property_counts,
        label_samples,
        group_key="label",
        sample_limit=safe_sample_limit,
    )
    relationship_props = _schema_properties(
        relationship_property_counts,
        relationship_samples,
        group_key="relationship_type",
        sample_limit=safe_sample_limit,
    )

    return {
        "labels": {
            str(row["label"]): {
                "count": int(row.get("node_count") or 0),
                "properties": label_props.get(str(row["label"]), {}),
            }
            for row in label_counts
        },
        "relationships": {
            str(row["relationship_type"]): {
                "count": int(row.get("relationship_count") or 0),
                "properties": relationship_props.get(str(row["relationship_type"]), {}),
            }
            for row in relationship_counts
        },
        "display_name_expression": "coalesce(n.name, n.display_name, n.full_name, n.title, n.key)",
    }


def _entity_key_from_table_row(row: dict[str, Any]) -> str | None:
    for key in ("entity_key", "person_key", "node_key", "key"):
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return None


def _lookup_entity_display_names(case_id: str, keys: list[str]) -> dict[str, str]:
    clean_keys = [key for key in dict.fromkeys(keys) if key]
    if not clean_keys:
        return {}
    with driver.session(default_access_mode=READ_ACCESS) as session:
        rows = session.run(
            """
            MATCH (n)
            WHERE n.case_id = $case_id AND n.key IN $keys
            RETURN n.key AS key,
                   coalesce(n.name, properties(n)['display_name'], properties(n)['full_name'], properties(n)['title'], properties(n)['label'], n.key) AS display_name
            """,
            case_id=case_id,
            keys=clean_keys,
        )
        return {
            str(row["key"]): str(row["display_name"])
            for row in rows
            if row.get("key") and row.get("display_name")
        }


def _enrich_table_rows_with_entity_names(case_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keys_to_resolve = [
        key
        for row in rows
        if _is_blank_display_value(row.get("name")) or _is_blank_display_value(row.get("display_name"))
        for key in [_entity_key_from_table_row(row)]
        if key
    ]
    lookup = _lookup_entity_display_names(case_id, keys_to_resolve)
    if not lookup:
        return rows

    enriched: list[dict[str, Any]] = []
    for row in rows:
        updated = dict(row)
        display_name = lookup.get(_entity_key_from_table_row(row) or "")
        if display_name:
            if "name" in updated and _is_blank_display_value(updated.get("name")):
                updated["name"] = display_name
            if "display_name" in updated and _is_blank_display_value(updated.get("display_name")):
                updated["display_name"] = display_name
            if "name" not in updated and "display_name" not in updated:
                updated["name"] = display_name
        enriched.append(updated)
    return enriched


def _find_paths(case_id: str, source_key: str, target_key: str, max_depth: int) -> list[dict[str, Any]]:
    depth = max(1, min(max_depth, 6))
    query = f"""
        MATCH (source {{key: $source_key, case_id: $case_id}})
        MATCH (target {{key: $target_key, case_id: $case_id}})
        MATCH path = allShortestPaths((source)-[*..{depth}]-(target))
        WHERE all(node IN nodes(path) WHERE node.case_id = $case_id)
          AND all(rel IN relationships(path) WHERE rel.case_id = $case_id
                  AND coalesce(rel.link_origin, '') <> 'source_files')
        RETURN
          [node IN nodes(path) | {{
            key: node.key,
            name: node.name,
            type: labels(node)[0],
            summary: left(coalesce(node.summary, ''), 500)
          }}] AS nodes,
          [rel IN relationships(path) | {{
            source: startNode(rel).key,
            target: endNode(rel).key,
            type: type(rel),
            properties: properties(rel)
          }}] AS relationships
        LIMIT 5
    """
    with driver.session(default_access_mode=READ_ACCESS) as session:
        rows = session.run(
            query,
            case_id=case_id,
            source_key=source_key,
            target_key=target_key,
        )
        return [to_jsonable(dict(row)) for row in rows]


def _graph_node_map(node: Any) -> dict[str, Any]:
    if not isinstance(node, dict):
        return {}
    props = node.get("properties") if isinstance(node.get("properties"), dict) else node
    labels = node.get("labels") if isinstance(node.get("labels"), list) else []
    key = node.get("key") or props.get("key") or node.get("id")
    return {
        "id": node.get("id") or key,
        "key": key,
        "name": node.get("name") or props.get("name") or props.get("display_name") or props.get("full_name") or props.get("title") or key,
        "type": node.get("type") or props.get("type") or (labels[0] if labels else None),
        "summary": node.get("summary") or props.get("summary"),
        "date": node.get("date") or props.get("date"),
        "amount": node.get("amount") or props.get("amount"),
        "properties": props if props is not node else {},
    }


def _relationship_map(rel: Any) -> dict[str, Any]:
    if not isinstance(rel, dict):
        return {}
    properties = rel.get("properties") if isinstance(rel.get("properties"), dict) else {}
    return {
        "source": rel.get("source") or rel.get("source_key") or properties.get("source") or properties.get("source_key"),
        "target": rel.get("target") or rel.get("target_key") or properties.get("target") or properties.get("target_key"),
        "type": rel.get("type") or rel.get("relationship_type") or properties.get("type"),
        "properties": properties,
    }


def _dedupe_graph(graph: dict[str, Any]) -> dict[str, Any]:
    nodes_by_key: dict[str, dict[str, Any]] = {}
    for raw in as_dict_list(graph.get("nodes")):
        node = _graph_node_map(raw)
        key = node.get("key")
        if key and key not in nodes_by_key:
            nodes_by_key[key] = node

    seen_links: set[tuple[str, str, str]] = set()
    links: list[dict[str, Any]] = []
    for raw in as_dict_list(graph.get("links")):
        link = _relationship_map(raw)
        source = link.get("source")
        target = link.get("target")
        rel_type = link.get("type") or "RELATED_TO"
        if not source or not target:
            continue
        marker = (str(source), str(target), str(rel_type))
        if marker in seen_links:
            continue
        seen_links.add(marker)
        links.append(link)

    return {"nodes": list(nodes_by_key.values()), "links": links}


GRAPH_KEY_FIELDS = {
    "key",
    "node_key",
    "entity_key",
    "transaction_key",
    "account_key",
    "person_key",
    "organization_key",
    "org_key",
    "company_key",
    "event_key",
    "communication_key",
    "location_key",
    "source_key",
    "target_key",
    "from_key",
    "to_key",
    "sender_key",
    "receiver_key",
    "payer_key",
    "payee_key",
    "beneficiary_key",
}


def _graph_key_value(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _looks_like_node_payload(value: dict[str, Any]) -> bool:
    if isinstance(value.get("properties"), dict) and (value.get("key") or value["properties"].get("key")):
        return True
    if isinstance(value.get("labels"), list) and isinstance(value.get("properties"), dict):
        return True
    return bool(value.get("key") and (value.get("name") or value.get("type") or value.get("summary")))


def _graph_node_from_payload(value: dict[str, Any]) -> dict[str, Any]:
    props = value.get("properties") if isinstance(value.get("properties"), dict) else value
    labels = value.get("labels") if isinstance(value.get("labels"), list) else []
    key = value.get("key") or props.get("key") or value.get("id")
    return {
        "id": value.get("id") or value.get("element_id") or key,
        "key": key,
        "name": value.get("name") or props.get("name") or props.get("display_name") or props.get("full_name") or props.get("title") or key,
        "type": value.get("type") or props.get("type") or (labels[0] if labels else None),
        "summary": value.get("summary") or props.get("summary"),
        "date": value.get("date") or props.get("date"),
        "amount": value.get("amount") or props.get("amount"),
        "properties": props if props is not value else {},
    }


def _extract_graph_selection(value: Any) -> tuple[dict[str, Any], list[str]]:
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    selected_keys: list[str] = []

    def add_key(candidate: Any) -> None:
        key = _graph_key_value(candidate)
        if key and key not in selected_keys:
            selected_keys.append(key)

    def add_node(raw: dict[str, Any]) -> None:
        node = _graph_node_from_payload(raw)
        key = node.get("key")
        if key:
            nodes.append(node)
            add_key(key)

    def add_link(raw: dict[str, Any]) -> None:
        link = _relationship_map(raw)
        source = link.get("source")
        target = link.get("target")
        if source and target:
            links.append(link)
            add_key(source)
            add_key(target)

    def visit(item: Any) -> None:
        if isinstance(item, list):
            for child in item:
                visit(child)
            return
        if not isinstance(item, dict):
            return

        for graph_nodes_key in ("nodes", "node_rows"):
            if isinstance(item.get(graph_nodes_key), list):
                for node in item[graph_nodes_key]:
                    if isinstance(node, dict):
                        add_node(node)
        for graph_links_key in ("links", "relationships", "relationship_rows"):
            if isinstance(item.get(graph_links_key), list):
                for link in item[graph_links_key]:
                    if isinstance(link, dict):
                        add_link(link)

        if _looks_like_node_payload(item):
            add_node(item)

        source = item.get("source") or item.get("source_key") or item.get("from_key") or item.get("sender_key") or item.get("payer_key")
        target = item.get("target") or item.get("target_key") or item.get("to_key") or item.get("receiver_key") or item.get("payee_key") or item.get("beneficiary_key")
        if source and target:
            add_link(
                {
                    "source": source,
                    "target": target,
                    "type": item.get("type") or item.get("relationship_type") or item.get("rel_type") or "RELATED_TO",
                    "properties": {
                        key: item.get(key)
                        for key in ("date", "amount", "currency", "detail", "confidence")
                        if item.get(key) is not None
                    },
                }
            )

        for key, candidate in item.items():
            normalized = str(key).lower()
            if normalized in GRAPH_KEY_FIELDS or normalized.endswith("_key"):
                add_key(candidate)

    visit(value)
    return _dedupe_graph({"nodes": nodes, "links": links}), selected_keys


def _merge_graphs(*graphs: dict[str, Any]) -> dict[str, Any]:
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    for graph in graphs:
        nodes.extend(as_dict_list(graph.get("nodes")))
        links.extend(as_dict_list(graph.get("links")))
    return _dedupe_graph({"nodes": nodes, "links": links})


def _limit_graph(
    graph: dict[str, Any],
    *,
    max_nodes: int,
    max_relationships: int,
    focus_keys: list[str] | None = None,
) -> dict[str, Any]:
    focus = set(focus_keys or [])
    nodes = as_dict_list(graph.get("nodes"))
    links = as_dict_list(graph.get("links"))
    degree: dict[str, int] = {}
    for link in links:
        source = str(link.get("source") or "")
        target = str(link.get("target") or "")
        if source:
            degree[source] = degree.get(source, 0) + 1
        if target:
            degree[target] = degree.get(target, 0) + 1

    ordered_nodes = sorted(
        nodes,
        key=lambda node: (
            0 if node.get("key") in focus else 1,
            -degree.get(str(node.get("key") or ""), 0),
            str(node.get("name") or node.get("key") or ""),
        ),
    )[:max_nodes]
    kept = {node.get("key") for node in ordered_nodes if node.get("key")}
    kept_links = [
        link
        for link in links
        if link.get("source") in kept and link.get("target") in kept
    ][:max_relationships]
    return {"nodes": ordered_nodes, "links": kept_links}


def _filter_graph(
    graph: dict[str, Any],
    *,
    node_types: list[str] | None = None,
    relationship_types: list[str] | None = None,
    include_bridge_nodes: bool = True,
    focus_keys: list[str] | None = None,
    max_nodes: int = 75,
    max_relationships: int = 200,
) -> dict[str, Any]:
    deduped = _dedupe_graph(graph)
    allowed_nodes = {item.lower() for item in (node_types or []) if item}
    allowed_rels = {item.upper() for item in (relationship_types or []) if item}
    focus = set(focus_keys or [])

    all_nodes = as_dict_list(deduped.get("nodes"))
    all_links = as_dict_list(deduped.get("links"))
    initial_keys = {
        node.get("key")
        for node in all_nodes
        if node.get("key")
        and (not allowed_nodes or str(node.get("type") or "").lower() in allowed_nodes or node.get("key") in focus)
    }
    links = [
        link
        for link in all_links
        if not allowed_rels or str(link.get("type") or "").upper() in allowed_rels
    ]

    if include_bridge_nodes and allowed_nodes:
        kept_keys = set(initial_keys)
        for link in links:
            source = link.get("source")
            target = link.get("target")
            if source in initial_keys or target in initial_keys:
                if source:
                    kept_keys.add(source)
                if target:
                    kept_keys.add(target)
    else:
        kept_keys = set(initial_keys)

    filtered = {
        "nodes": [node for node in all_nodes if node.get("key") in kept_keys],
        "links": [
            link
            for link in links
            if link.get("source") in kept_keys and link.get("target") in kept_keys
        ],
    }
    return _limit_graph(
        filtered,
        max_nodes=max_nodes,
        max_relationships=max_relationships,
        focus_keys=focus_keys,
    )


def _query_nodes_graph(case_id: str, node_keys: list[str] | None, node_types: list[str] | None, limit: int) -> dict[str, Any]:
    with driver.session(default_access_mode=READ_ACCESS) as session:
        rows = session.run(
            """
            MATCH (n)
            WHERE n.case_id = $case_id
              AND (size($node_keys) = 0 OR n.key IN $node_keys)
              AND (size($node_types) = 0 OR labels(n)[0] IN $node_types)
            RETURN n.id AS id, n.key AS key, n.name AS name, labels(n)[0] AS type,
                   n.summary AS summary, n.date AS date, n.amount AS amount,
                   properties(n) AS properties
            ORDER BY coalesce(n.date, ''), coalesce(n.name, n.key)
            LIMIT $limit
            """,
            case_id=case_id,
            node_keys=node_keys or [],
            node_types=node_types or [],
            limit=max(1, min(limit, 250)),
        )
        nodes = [_graph_node_map(dict(row)) for row in rows]
    return {"nodes": nodes, "links": []}


def _selected_subgraph(
    case_id: str,
    *,
    node_keys: list[str],
    relationship_types: list[str] | None,
    limit: int,
    max_relationships: int,
) -> dict[str, Any]:
    clean_keys = [key for key in dict.fromkeys(node_keys or []) if key]
    if not clean_keys:
        return {"nodes": [], "links": []}
    with driver.session(default_access_mode=READ_ACCESS) as session:
        record = session.run(
            """
            MATCH (n)
            WHERE n.case_id = $case_id AND n.key IN $node_keys
            WITH n
            LIMIT $limit
            WITH collect(DISTINCT n) AS selected
            UNWIND selected AS n
            WITH selected, collect(DISTINCT {
                id: n.id, key: n.key, name: n.name, type: labels(n)[0],
                summary: n.summary, date: n.date, amount: n.amount, properties: properties(n)
            }) AS nodes
            OPTIONAL MATCH (a)-[r]-(b)
            WHERE a IN selected
              AND b IN selected
              AND r.case_id = $case_id
              AND (size($relationship_types) = 0 OR type(r) IN $relationship_types)
            WITH nodes, collect(DISTINCT CASE WHEN r IS NULL THEN NULL ELSE {
                source: startNode(r).key, target: endNode(r).key,
                type: type(r), properties: properties(r)
            } END) AS links
            RETURN nodes, links
            """,
            case_id=case_id,
            node_keys=clean_keys,
            relationship_types=relationship_types or [],
            limit=max(1, min(limit, 250)),
        ).single()
    if not record:
        return {"nodes": [], "links": []}
    return {
        "nodes": [item for item in (record["nodes"] or []) if item],
        "links": [item for item in (record["links"] or []) if item][: max(0, min(max_relationships, 500))],
    }


def _transaction_flow_graph(
    case_id: str,
    *,
    node_keys: list[str] | None,
    neighbor_types: list[str],
    relationship_types: list[str] | None,
    limit: int,
) -> dict[str, Any]:
    clean_keys = [key for key in dict.fromkeys(node_keys or []) if key]
    with driver.session(default_access_mode=READ_ACCESS) as session:
        if clean_keys:
            rows = session.run(
                """
                MATCH (focus)
                WHERE focus.case_id = $case_id AND focus.key IN $node_keys
                MATCH path = (focus)-[*0..3]-(t:Transaction)
                WHERE t.case_id = $case_id
                  AND all(node IN nodes(path) WHERE node.case_id = $case_id)
                  AND all(rel IN relationships(path) WHERE rel.case_id = $case_id)
                WITH t, collect(DISTINCT path) AS focus_paths
                ORDER BY coalesce(t.date, ''), coalesce(t.name, t.key)
                LIMIT $limit
                WITH collect(DISTINCT t) AS transactions, collect(focus_paths) AS focus_path_groups
                WITH transactions, reduce(paths = [], group IN focus_path_groups | paths + group) AS focus_paths
                UNWIND transactions AS t
                OPTIONAL MATCH direct_path = (t)-[r]-(n)
                WHERE r.case_id = $case_id
                  AND n.case_id = $case_id
                  AND (size($neighbor_types) = 0 OR labels(n)[0] IN $neighbor_types)
                  AND (size($relationship_types) = 0 OR type(r) IN $relationship_types)
                WITH transactions, focus_paths, collect(DISTINCT direct_path) AS direct_paths
                WITH [path IN focus_paths + direct_paths WHERE path IS NOT NULL] AS paths
                WITH reduce(raw_nodes = [], path IN paths | raw_nodes + nodes(path)) AS graph_nodes,
                     reduce(raw_rels = [], path IN paths | raw_rels + relationships(path)) AS graph_rels
                RETURN
                  [node IN graph_nodes | {
                    id: node.id, key: node.key, name: node.name, type: labels(node)[0],
                    summary: node.summary, date: node.date, amount: node.amount, properties: properties(node)
                  }] AS nodes,
                  [rel IN graph_rels | {
                    source: startNode(rel).key, target: endNode(rel).key,
                    type: type(rel), properties: properties(rel)
                  }] AS links
                """,
                case_id=case_id,
                node_keys=clean_keys,
                neighbor_types=neighbor_types,
                relationship_types=relationship_types or [],
                limit=max(1, min(limit, 250)),
            )
        else:
            rows = session.run(
                """
                MATCH (t:Transaction)
                WHERE t.case_id = $case_id
                WITH t
                ORDER BY coalesce(t.date, ''), coalesce(t.name, t.key)
                LIMIT $limit
                OPTIONAL MATCH (t)-[r]-(n)
                WHERE r.case_id = $case_id
                  AND n.case_id = $case_id
                  AND (size($neighbor_types) = 0 OR labels(n)[0] IN $neighbor_types)
                  AND (size($relationship_types) = 0 OR type(r) IN $relationship_types)
                WITH collect(DISTINCT t) + collect(DISTINCT n) AS raw_nodes, collect(DISTINCT r) AS raw_rels
                WITH [node IN raw_nodes WHERE node IS NOT NULL] AS graph_nodes,
                     [rel IN raw_rels WHERE rel IS NOT NULL] AS graph_rels
                RETURN
                  [node IN graph_nodes | {
                    id: node.id, key: node.key, name: node.name, type: labels(node)[0],
                    summary: node.summary, date: node.date, amount: node.amount, properties: properties(node)
                  }] AS nodes,
                  [rel IN graph_rels | {
                    source: startNode(rel).key, target: endNode(rel).key,
                    type: type(rel), properties: properties(rel)
                  }] AS links
                """,
                case_id=case_id,
                neighbor_types=neighbor_types,
                relationship_types=relationship_types or [],
                limit=max(1, min(limit, 250)),
            )
        record = rows.single()
    if not record:
        return {"nodes": [], "links": []}
    return {
        "nodes": [item for item in (record["nodes"] or []) if item],
        "links": [item for item in (record["links"] or []) if item],
    }


def _shortest_path_graph(case_id: str, node_keys: list[str], max_depth: int) -> dict[str, Any]:
    if len(node_keys) < 2:
        return {"nodes": [], "links": []}
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    for source_key, target_key in combinations(list(dict.fromkeys(node_keys))[:8], 2):
        for row in _find_paths(case_id, source_key, target_key, max_depth):
            nodes.extend(row.get("nodes") or [])
            links.extend(row.get("relationships") or [])
    return _dedupe_graph({"nodes": nodes, "links": links})


def _proposal_tools(context: AgentToolContext) -> list[StructuredTool]:
    from services.agent.proposal_tools import make_proposal_tools
    return make_proposal_tools(context)


def make_agent_tools(context: AgentToolContext) -> list[StructuredTool]:
    def scoped_graph(graph: dict[str, Any]) -> dict[str, Any]:
        if context.allowed_entity_keys is None:
            return graph
        allowed = context.allowed_entity_keys
        nodes = [node for node in graph.get("nodes", []) if node.get("key") in allowed]
        node_keys = {node.get("key") for node in nodes}
        links = [
            link for link in graph.get("links", [])
            if link.get("source") in node_keys and link.get("target") in node_keys
        ]
        return {**graph, "nodes": nodes, "links": links}

    def scope_error(tool_name: str, capability: str) -> dict[str, Any]:
        message = (
            f"{capability} is unavailable while the agent is restricted to the Significant layer. "
            "Switch the case layer to All data to use it."
        )
        return context.result(
            tool_name,
            {"error": message},
            summary=message,
            status="error",
            error=message,
        )

    def request_clarification(
        question: str,
        options: list[dict[str, Any]],
        allow_free_text: bool = True,
        reason: str | None = None,
    ) -> dict[str, Any]:
        raw_options = [
            option.model_dump() if isinstance(option, BaseModel) else option
            for option in options
            if isinstance(option, (dict, BaseModel))
        ]
        both = _answer_both_option(raw_options)
        if both:
            # A choice to have every reading is no choice: the person would take it. Answer each reading instead of
            # handing the question back (probe 22 Nov: a follow-up the thread had fixed got only an ask-back).
            message = ANSWER_BOTH % both
            return context.result("request_clarification", {"asked": False, "reason": message},
                                  summary=message, status="error", error=message)
        clarification = {
            "question": question,
            "options": [
                {
                    "id": str(option.get("id") or f"option_{index}"),
                    "label": str(option.get("label") or option.get("id") or f"Option {index}"),
                    "description": option.get("description"),
                }
                for index, option in enumerate(raw_options[:4], start=1)
            ],
            "allow_free_text": allow_free_text,
            "context": {"reason": reason or "agent_requested_clarification"},
        }
        return context.result(
            "request_clarification",
            {"clarification": clarification},
            summary=f"Requested clarification: {question}",
            artifact=None,
        ) | {"clarification": clarification}

    phone_totals_cache: dict[str, Any] = {}

    def phone_totals() -> dict[str, Any]:
        """The case's phone totals, read once per run, for the sentences the non-phone tools carry (07 7.1)."""
        if "t" not in phone_totals_cache:
            from services.agent import phone_tools
            try:
                with (context.ledger_session_factory or _financial_session)() as db:
                    phone_totals_cache["t"] = phone_tools.totals(db.connection(), uuid.UUID(context.case_id))
            except Exception:
                logger.exception("Agent phone totals failed for case %s", context.case_id)
                phone_totals_cache["t"] = {"phones": 0, "messages_and_calls": 0, "location_points": 0,
                                           "unreadable": True}
        return phone_totals_cache["t"]

    def phone_note(what: str = "Phone messages and calls") -> str | None:
        from services.agent import phone_tools
        t = phone_totals()
        if t.get("unreadable"):
            return "The phones could not be counted just now; this result does not include phone records."
        return phone_tools.not_in_result_sentence(t, what)

    def get_case_overview() -> dict[str, Any]:
        if context.significant_scope:
            graph = graph_service.get_graph_structure(
                context.case_id,
                entity_keys=sorted(context.allowed_entity_keys or set()),
            )
            entity_types: dict[str, int] = {}
            relationship_types: dict[str, int] = {}
            for node in graph.get("nodes", []):
                label = str(node.get("type") or "Other")
                entity_types[label] = entity_types.get(label, 0) + 1
            for link in graph.get("links", []):
                rel_type = str(link.get("type") or "RELATED_TO")
                relationship_types[rel_type] = relationship_types.get(rel_type, 0) + 1
            compact = {
                "scope": "significant",
                "total_nodes": len(graph.get("nodes", [])),
                "total_relationships": len(graph.get("links", [])),
                "entity_types": entity_types,
                "relationship_types": relationship_types,
                "sample_entities": graph.get("nodes", [])[:25],
            }
        else:
            summary = graph_service.get_graph_summary(context.case_id)
            compact = {
                "scope": "all",
                "total_nodes": summary.get("total_nodes", 0),
                "total_relationships": summary.get("total_relationships", 0),
                "entity_types": summary.get("entity_types", {}),
                "relationship_types": summary.get("relationship_types", {}),
                "sample_entities": (summary.get("entities") or [])[:25],
            }
        compact["sample_note"] = (
            f"sample_entities shows {len(compact['sample_entities'])} of {compact['total_nodes']} entities, as a "
            "sample; search or query the graph for the others."
        )
        phone_sentence = ""
        if not context.significant_scope:
            # 07 section 8: the agent overview counts phone records (a phones-only case is not an empty case).
            t = phone_totals()
            compact["phones"] = {k: v for k, v in t.items() if k != "unreadable"}
            if t.get("unreadable"):
                phone_sentence = " The phones could not be counted just now."
            elif t.get("phones"):
                phone_sentence = (f" The case's {t['phones']} phone{'s' if t['phones'] != 1 else ''} hold "
                                  f"{t['messages_and_calls']:,} messages and calls and {t['location_points']:,} "
                                  "location points; read them with the phone tools.")
        return context.result(
            "get_case_overview",
            compact,
            summary=(
                f"Case has {compact['total_nodes']} nodes and "
                f"{compact['total_relationships']} relationships." + phone_sentence
            ),
        )

    def graph_search(one: str, limit: int, offset: int, exact: bool) -> dict[str, Any]:
        """One graph search (lx-searchfix A, D): the case search's graph kind (names, the names phones save for the
        same person, initials, meaning), as entities with their name and type, best first, then the connections
        found. ``exact``: the graph's name lookup with the words as typed."""
        if exact:
            rows = graph_service.search_nodes(query=one, limit=offset + limit + 1, case_id=context.case_id)
            if context.allowed_entity_keys is not None:
                rows = [row for row in rows if row.get("key") in context.allowed_entity_keys]
            page = rows[offset:offset + limit]
            more = len(rows) > offset + limit
            return {"query": one, "how": "the words as typed, in names, keys, summaries, notes and aliases",
                    "entities": page, "count": len(page), "total": None if more else len(rows),
                    "next_offset": offset + limit if more else None,
                    "note": "More entities hold these words; read the next page." if more else None}
        from services.case_search import service as CS
        with (context.ledger_session_factory or _financial_session)() as db:
            r = CS.ranked(db.connection(), context.case_id, one, kinds=("graph",), rank=GRAPH_RANK)
        ents, links = [], []
        for c in r["candidates"]:
            cite = c.get("cite") or ""
            if c.get("area") == "graph" and cite.startswith("entity://"):
                key = cite[len("entity://"):]
                if context.allowed_entity_keys is None or key in context.allowed_entity_keys:
                    ents.append(c)
            elif c.get("area") == "relationships":
                links.append(c)
        # another entity sharing a word of the name asked ("Pell Hardware" for "Dorian Pell") after the rest
        ents = [c for c in ents if not c.get("other_name")] + [c for c in ents if c.get("other_name")]
        page = ents[offset:offset + limit]
        nodes = {n["key"]: n for n in graph_service.nodes_by_keys(
            [c["cite"][len("entity://"):] for c in page], case_id=context.case_id)}
        rows = []
        for c in page:
            key = c["cite"][len("entity://"):]
            node = dict(nodes.get(key) or c.get("node") or {"key": key, "name": c.get("title")})
            node["matched"] = c.get("sources") or []
            for k in ("found_by", "other_name", "score", "reason"):
                if c.get(k) is not None:
                    node[k] = c[k]
            rows.append(node)
        nxt = offset + len(page) if offset + len(page) < len(ents) else None
        shown_links = links[:GRAPH_LINKS] if offset == 0 else []
        out = {"query": one, "how": "names, the names phones save for the same person, initials, and meaning; "
               "best first", "entities": rows, "count": len(rows), "total": len(ents), "next_offset": nxt,
               "connections": [{"title": l.get("title") or "", "cite": l.get("cite") or "",
                                "text": sanitize_text((l.get("text") or "")[:600])} for l in shown_links],
               "connections_found": len(links), "searched": r["searched"], "not_searched": r["not_searched"],
               "meaning_search": r["meaning_search"], "notes": [n for n in r["notes"] if n]}
        if len(links) > len(shown_links):
            out["notes"].append("%d connections found; %d shown. search_case reads them all." % (
                len(links), len(shown_links)))
        if nxt is not None:
            out["notes"].append("%d entities found; read the next page (offset=%d) before concluding one is absent."
                                % (len(ents), nxt))
        if not ents:
            out["why_empty"] = ("No graph entity matched '%s' by name, by a name a phone saves, by initials or by "
                                "meaning%s." % (one, "" if r["meaning_search"] else " (meaning search was unavailable)"))
        return out

    def search_graph_entities(query: str | None = None, limit: int = GRAPH_PAGE, queries: list[str] | None = None,
                              offset: int = 0, exact: bool = False) -> dict[str, Any]:
        if queries:
            asked = list(dict.fromkeys(q for q in ([query] if query else []) + list(queries) if q and q.strip()))
            if len(asked) > MAX_MANY:
                raise ValueError("At most %d names in one call; this call gave %d." % (MAX_MANY, len(asked)))
            searches = [graph_search(one, limit, offset, exact) for one in asked]
            return context.result(
                "search_graph_entities", {"searches": searches, "count": sum(x["count"] for x in searches)},
                summary="Searched %d names: %s." % (len(searches), "; ".join(
                    "'%s' %d of %s" % (x["query"], x["count"], x["total"] if x["total"] is not None else "more")
                    for x in searches)))
        if not query:
            raise ValueError("Give query, or queries with up to %d names." % MAX_MANY)
        out = graph_search(query, limit, offset, exact)
        return context.result(
            "search_graph_entities", out,
            summary="Found %s graph entities for '%s', showing %d from %d%s." % (
                out["total"] if out["total"] is not None else "more than %d" % out["count"], query, out["count"],
                offset, "; next page offset=%d" % out["next_offset"] if out["next_offset"] is not None else ""),
        )

    def inspect_graph_schema(
        labels: list[str] | None = None,
        relationship_types: list[str] | None = None,
        sample_limit: int = 3,
    ) -> dict[str, Any]:
        if context.significant_scope:
            return scope_error("inspect_graph_schema", "Case-wide schema sampling")
        schema = _inspect_graph_schema(
            context.case_id,
            labels=labels,
            relationship_types=relationship_types,
            sample_limit=sample_limit,
        )
        return context.result(
            "inspect_graph_schema",
            schema,
            summary=(
                f"Inspected {len(schema.get('labels') or {})} node label(s) and "
                f"{len(schema.get('relationships') or {})} relationship type(s)."
            ),
        )

    def get_entity_details(entity_key: str | None = None, entity_keys: list[str] | None = None) -> dict[str, Any]:
        if entity_keys:
            entities = []
            for key in _keys_given(entity_key, entity_keys):
                if context.allowed_entity_keys is not None and key not in context.allowed_entity_keys:
                    entities.append({"key": key, "entity": None, "note": "Not in the Significant layer."})
                    continue
                entities.append({"key": key, "entity": graph_service.get_node_details(key, case_id=context.case_id)})
            found = sum(1 for e in entities if e["entity"])
            return context.result("get_entity_details", {"entities": entities, "count": found},
                summary="Loaded details for %d of %d keys." % (found, len(entities)))
        if context.allowed_entity_keys is not None and entity_key not in context.allowed_entity_keys:
            return context.result(
                "get_entity_details",
                {"entity": None},
                summary=f"{entity_key} is not in the Significant layer.",
            )
        details = graph_service.get_node_details(entity_key, case_id=context.case_id)
        return context.result(
            "get_entity_details",
            {"entity": details},
            summary=(f"Loaded details for {entity_key}." if details else f"No entity found for key {entity_key}."),
        )

    def get_entity_neighborhood(entity_key: str | None = None, depth: int = 1, entity_keys: list[str] | None = None,
                                relationship_types: list[str] | None = None) -> dict[str, Any]:
        if entity_keys or relationship_types:
            keys = _keys_given(entity_key, entity_keys)
            wanted = {t.strip().upper() for t in relationship_types or [] if t and t.strip()}
            graphs = []
            for key in keys:
                if context.allowed_entity_keys is not None and key not in context.allowed_entity_keys:
                    graphs.append({"key": key, "nodes": [], "links": [], "note": "Not in the Significant layer."})
                    continue
                graph = scoped_graph(graph_service.get_node_with_neighbours(key, depth=depth, case_id=context.case_id))
                links = graph.get("links") or []
                if wanted:
                    kept = [l for l in links if str(l.get("type") or "").upper() in wanted]
                    ends = {key} | {str(l.get(e)) for l in kept for e in ("source", "target")}
                    graph = {**graph, "links": kept,
                             "nodes": [n for n in graph.get("nodes") or [] if str(n.get("key")) in ends],
                             "links_of_other_types": len(links) - len(kept)}
                graphs.append({"key": key, **graph})
            return context.result("get_entity_neighborhood", {"neighborhoods": graphs},
                summary="Loaded %s." % "; ".join("%s around %s" % (_graph_counts(g), g["key"]) for g in graphs))
        if entity_key is None:
            raise ValueError("Give entity_key, or entity_keys with up to %d keys." % MAX_MANY)
        if context.allowed_entity_keys is not None and entity_key not in context.allowed_entity_keys:
            return context.result(
                "get_entity_neighborhood",
                {"nodes": [], "links": []},
                summary=f"{entity_key} is not in the Significant layer.",
            )
        graph = graph_service.get_node_with_neighbours(entity_key, depth=depth, case_id=context.case_id)
        graph = scoped_graph(graph)
        return context.result(
            "get_entity_neighborhood",
            graph,
            summary=f"Loaded {_graph_counts(graph)} around {entity_key}.",
        )

    def find_paths_between_entities(source_key: str, target_key: str, max_depth: int = 4) -> dict[str, Any]:
        if context.allowed_entity_keys is not None and (
            source_key not in context.allowed_entity_keys or target_key not in context.allowed_entity_keys
        ):
            return context.result(
                "find_paths_between_entities",
                {"paths": [], "count": 0},
                summary="Both endpoints must be in the Significant layer.",
            )
        paths = _find_paths(context.case_id, source_key, target_key, max_depth)
        if context.allowed_entity_keys is not None:
            paths = [
                path for path in paths
                if all(node.get("key") in context.allowed_entity_keys for node in path.get("nodes", []))
            ]
        return context.result(
            "find_paths_between_entities",
            {"paths": paths, "count": len(paths)},
            summary=f"Found {len(paths)} shortest path(s) between {source_key} and {target_key}.",
        )

    scope_documents: list[str] | None = None

    def _document_passages(vector_db, embedding, query: str, wanted: int,
                           include_below_floor: bool = False) -> tuple[list[dict[str, Any]], int]:
        """Chat's passages for this query (lx-retrieval E): the chunks by meaning, then the passages behind the
        graph connections of the entities found, ranked together (rag_service.search_passages). In the Significant
        layer only the documents linked to its entities are searched, and only its entities are read."""
        nonlocal scope_documents
        from config import CHUNK_SEARCH_TOP_K
        from services.rag_service import rag_service
        from services.retrieval_fusion import min_similarity, similarity
        from services.vector_search_settings import get_confidence_threshold
        top_k = max(wanted, CHUNK_SEARCH_TOP_K)
        where: dict[str, Any] = {"case_id": context.case_id}
        if context.significant_scope:
            keys = list(context.allowed_entity_keys or [])
            scope_documents = rag_service._chunk_doc_keys(
                rag_service._get_documents_for_entities(keys, context.case_id), context.case_id)
            if not scope_documents:
                return [], 0
            where = {"$and": [{"case_id": context.case_id}, {"doc_key": {"$in": scope_documents}}]}
        chunks = vector_db.search_chunks(embedding, top_k=top_k, filter_metadata=where)
        # lx-agentquick C: the relevance floor chat applies (rag_service.search_passages' caller). Chunks below it
        # are counted and, with include_below_floor, returned marked; never dropped without a count.
        floor = min_similarity(get_confidence_threshold())
        space = rag_service._chunk_space()
        below = [c for c in chunks if c.get("distance") is not None
                 and similarity(c["distance"], space) < floor - 1e-12]
        below_ids = {id(c) for c in below}
        kept = chunks if include_below_floor else [c for c in chunks if id(c) not in below_ids]
        for c in below:
            c["below_floor"] = True
        try:
            return rag_service.search_passages(
                query, context.case_id, kept, query_embedding=embedding, vectors=vector_db,
                scope_entity_keys=list(context.allowed_entity_keys) if context.significant_scope else None), len(below)
        except Exception:  # noqa: BLE001 - the meaning search's own order, as before
            logger.exception("Graph passages could not be added for case %s", context.case_id)
            return sorted(kept, key=lambda c: c.get("distance") if c.get("distance") is not None else 9.0), len(below)

    def case_documents(query: str, limit: int, offset: int) -> dict[str, Any]:
        """Documents through the case search (lx-searchfix A): passages by meaning and documents by their words,
        fused, best first, whole passages cut around the match."""
        from services.agent.phone_cross_tools import AGENT_PAGE_CHARS
        from services.case_search import service as CS
        with (context.ledger_session_factory or _financial_session)() as db:
            # passages, not statement pages: a statement's page holds every row of a month, so 13 of them ranked
            # above a tow invoice for "tow invoice on the night of 12 April" (18 Nov); the ledger and search_case
            # read statements
            res = CS.search(db.connection(), context.case_id, query, kinds=("documents",), areas=("documents",),
                            offset=offset,
                            limit=limit, page_chars=AGENT_PAGE_CHARS, rank=DOC_RANK)
        chunks = []
        for h in res["hits"]:
            chunks.append({k: v for k, v in {
                "n": h["n"], "filename": h.get("title"), "kind": h.get("kind_label"), "cite": h.get("cite"),
                "text": sanitize_text(h.get("text")), "unit": h.get("unit"),
                "chars_not_shown": h.get("chars_not_shown") or None, "matched": h.get("matched"),
                "grade": h.get("grade"), "score": h.get("score"), "reason": h.get("reason"),
                "also_at": h.get("also_at") or None, "read_by_a_model": h.get("read_by_a_model") or None}.items()
                if v is not None})
        notes = list(res.get("notes") or [])
        if res.get("next_offset") is not None:
            notes.append("%d passages found, %d shown; read the next page (offset=%d) before concluding a document "
                         "says nothing about it." % (res["total"], res["shown"], res["next_offset"]))
        data = {"available": True, "search": "meaning and words" if res.get("meaning_search") else "words",
                "chunks": chunks, "count": len(chunks), "offset": offset, "total_matching": res["total"],
                "returned": len(chunks), "next_offset": res["next_offset"], "has_more": res["next_offset"] is not None,
                "grades": res.get("grades"), "grade_rule": res.get("grade_rule"), "reranked": res.get("reranked"),
                "meaning_search": res.get("meaning_search"), "searched": res.get("searched"),
                "not_searched": res.get("not_searched"), "why_empty": res.get("why_empty"), "notes": notes,
                "understood": res.get("understood")}
        return context.result("search_documents", data, summary="Found %d document passages for '%s' by "
                              "%s, best first; showing %d from %d.%s" % (
                                  res["total"], query, data["search"], len(chunks), offset,
                                  (" Next page offset=%d." % res["next_offset"]) if res["next_offset"] is not None
                                  else ""))

    def search_documents(query: str, limit: int = DOC_PAGE, offset: int = 0, include_below_floor: bool = False,
                         exact: bool = False) -> dict[str, Any]:
        if not exact and not include_below_floor and not context.significant_scope:
            try:
                return case_documents(query, limit, offset)
            except Exception:  # noqa: BLE001 - the passage search below still answers, and says how it searched
                logger.exception("Case search of documents failed for case %s", context.case_id)
        nonlocal scope_documents
        scope_documents = None
        below_floor_count = 0
        from services import meaning_search
        from services.vector_db_service import get_vector_db_health

        health = get_vector_db_health()
        vector_db = get_vector_db_service()
        from services.embedding_service import embedding_service
        failure: tuple[str, str] | None = None
        chunks: list[dict[str, Any]] = []
        if vector_db is None:
            failure = ("vector_store", "the vector store is not available: %s"
                       % (health.get("reason") or "not configured"))
        elif embedding_service is None:
            failure = ("not_configured", "the search service (OpenAI) is not configured")
        else:
            try:
                from postgres.models.cost_record import CostJobType
                from services.ai_costs_service import ai_cost_context
                with ai_cost_context(job_type=CostJobType.AI_ASSISTANT, case_id=uuid.UUID(str(context.case_id)),
                                     description="Agent document search"):
                    embedding = embedding_service.generate_embedding(query)
                chunks, below_floor_count = _document_passages(vector_db, embedding, query, offset + limit,
                                                               include_below_floor)
            except Exception as exc:  # noqa: BLE001 - every failure falls back to the words (lx-docsearch 1)
                logger.warning("Meaning search failed for case %s: %s", context.case_id, exc)
                failure = meaning_search.describe_failure(exc)
        if failure is None and context.significant_scope and scope_documents is not None and not scope_documents:
            message = ("No document is linked to the entities in the Significant layer, so no document was searched. "
                       "Switch the case layer to All data to search every document.")
            return context.result("search_documents", {"available": True, "search": "meaning", "chunks": [],
                                                       "count": 0, "offset": offset, "scope": "significant",
                                                       "search_coverage": {"search": "meaning", "note": message}},
                                  summary=message)
        collection = getattr(vector_db, "chunk_collection", None) if vector_db is not None else None
        gap = None
        if collection is not None:
            try:
                with (context.ledger_session_factory or _financial_session)() as gap_db:
                    gap = meaning_search.vector_gap(context.case_id, db=gap_db, collection=collection)
            except Exception:  # noqa: BLE001 - the gap sentence then says it could not be measured
                logger.exception("Vector gap could not be measured for case %s", context.case_id)
        if failure is not None:
            if context.significant_scope:
                return scope_error("search_documents", "Document search by words")
            return word_search_documents_result(query, limit, offset, failure, gap)
        from services.case_citations import chunk_cite
        compact = []
        for chunk in chunks[offset:offset + limit]:
            entry = {
                "id": chunk.get("id"),
                "text": sanitize_text(chunk.get("text")),
                "metadata": chunk.get("metadata") or {},
                "distance": chunk.get("distance"),
                # the passage's doc:// citation (file id and page; no page when the passage gives none)
                "cite": chunk_cite(chunk.get("metadata") or {}),
            }
            about = chunk.get("_about") or ([chunk["about"]] if chunk.get("about") else [])
            if about:
                entry["source_of"] = about  # the graph connections and entities this passage was read for
            if chunk.get("quote"):
                entry["quote"] = sanitize_text(chunk["quote"])
            if chunk.get("below_floor"):
                entry["below_floor"] = True
            compact.append(entry)
        gap_note = meaning_search.gap_sentence(gap)
        coverage = {"search": "meaning", "note": gap_note,
                    "documents_without_vector": (gap or {}).get("documents_without_vector"),
                    "documents_with_text": (gap or {}).get("documents_with_text"),
                    "documents_without_text": (gap or {}).get("documents_without_text")}
        total = len(chunks)
        next_offset = offset + len(compact) if offset + len(compact) < total else None
        floor_note = (f"{below_floor_count} more passage(s) fell below the relevance floor"
                      + (" and are included, marked below_floor." if include_below_floor
                         else "; pass include_below_floor to read them.")) if below_floor_count else None
        coverage["below_floor"] = below_floor_count
        coverage["floor_note"] = floor_note
        return context.result(
            "search_documents",
            {"available": True, "search": "meaning", "health": health, "chunks": compact, "count": len(compact),
             "offset": offset, "total_matching": total, "returned": len(compact), "next_offset": next_offset,
             "has_more": next_offset is not None, "below_floor": below_floor_count,
             "vector_gap": meaning_search.public_gap(gap), "search_coverage": coverage},
            summary=f"Found {total} passage(s) above the relevance floor, showing {len(compact)} from {offset}."
            + (f" {floor_note}" if floor_note else "") + (f" {gap_note}" if gap_note else ""),
        )

    def word_search_documents_result(query: str, limit: int, offset: int, failure: tuple[str, str],
                                     gap: dict[str, Any] | None) -> dict[str, Any]:
        """Meaning search failed: the query's words, through the case word search, said so (lx-docsearch 1, 2)."""
        from services import meaning_search
        from services.case_citations import doc_href
        code, reason = failure
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                found = meaning_search.word_search_documents(db, case_id=context.case_id, query=query,
                                                             limit=limit, offset=offset)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Word search fallback failed for case %s", context.case_id)
            message = ("Meaning search unavailable (%s), and the word search could not run either (%s). "
                       "No document was searched." % (reason, type(exc).__name__))
            return context.result(
                "search_documents",
                {"available": False, "reason": message, "reason_code": code, "chunks": [],
                 "search_coverage": {"search": None, "note": message, "meaning_reason": reason}},
                summary=message, status="error", error=message)
        note = meaning_search.fallback_note(reason, searchable_documents=found["searchable_documents"],
                                            case_documents=found["case_documents"])
        results = []
        for doc in found["documents"]:
            for match in doc["matches"]:
                results.append({k: v for k, v in {
                    "evidence_file_id": doc["evidence_file_id"], "filename": doc["filename"],
                    "page": match.get("page_number"), "record_uid": match.get("record_uid"),
                    "cite": (doc_href(doc["evidence_file_id"], match.get("page_number"), _second(match))
                             if doc.get("evidence_file_id") else None),
                    "location": match.get("location_label"), "folder_path": doc.get("folder_path"),
                    "read_by": match.get("reader"),
                    "match": "word (literal), not a meaning match", "matched": match.get("term"),
                    "snippet": sanitize_text(match.get("snippet")),
                    "document_word_hits": doc["total_matches"],
                    "document_terms_matched": doc["terms_matched"],
                    "document_phrase_matched": doc["phrase_matched"]}.items() if v is not None})
        not_searched = found["case_documents"] - found["searchable_documents"]
        extra = []
        if not_searched > 0:
            extra.append("%d document(s) have no stored text and were not searched." % not_searched)
        if found["terms_not_searched"]:
            extra.append("Terms not searched (over %d): %s." % (meaning_search.MAX_TERMS,
                                                                 ", ".join(found["terms_not_searched"])))
        coverage = {"search": "word", "note": note, "meaning_reason": reason, "meaning_reason_code": code,
                    "case_documents": found["case_documents"],
                    "searchable_documents": found["searchable_documents"],
                    "documents_without_text": max(0, not_searched),
                    "terms_not_searched": found["terms_not_searched"],
                    "documents_without_vector": (gap or {}).get("documents_without_vector")}
        data = {
            "available": True, "search": "word", "note": note,
            "meaning_search": {"available": False, "reason": reason, "reason_code": code},
            "query": query, "terms_searched": found["terms_searched"], "phrase_searched": found["phrase_searched"],
            "terms_not_searched": found["terms_not_searched"],
            "case_documents": found["case_documents"], "searchable_documents": found["searchable_documents"],
            "total": found["total_documents"], "returned": found["returned_documents"], "offset": offset,
            "next_offset": found["next_offset"], "results": results,
            "vector_gap": meaning_search.public_gap(gap), "search_coverage": coverage,
        }
        summary = "%s %d document(s) hold the words; %d returned%s. %s" % (
            note, found["total_documents"], found["returned_documents"],
            "" if found["next_offset"] is None else " (next page: offset %d)" % found["next_offset"],
            " ".join(extra)) + " Word hits are literal matches, not meaning matches."
        return context.result("search_documents", data, summary=" ".join(summary.split()))

    def search_exact_words(words: str, limit: int = 8, offset: int = 0) -> dict[str, Any]:
        """Exact words across the case's stored text: a citation and a reader per hit, with true totals."""
        if context.significant_scope:
            return scope_error("search_exact_words", "Case-wide word search")
        from services import meaning_search
        from services.case_citations import doc_href
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                found = meaning_search.exact_words_documents(db, case_id=context.case_id, query=words.strip(),
                                                             limit=limit, offset=offset)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Exact word search failed for case %s", context.case_id)
            message = "The word search could not run (%s). No document was searched." % type(exc).__name__
            return context.result("search_exact_words", {"available": False, "reason": message, "results": []},
                                  summary=message, status="error", error=message)
        results = [{key: value for key, value in {
            "evidence_file_id": doc["evidence_file_id"], "filename": doc["filename"],
            "folder_path": doc["folder_path"], "page": match.get("page_number"),
            "location": match.get("location_label"), "record_uid": match.get("record_uid"),
            "cite": doc_href(doc["evidence_file_id"], match.get("page_number"), _second(match)),
            "read_by": match.get("reader"), "snippet": sanitize_text(match.get("snippet")),
            "document_hits": doc["total_matches"],
        }.items() if value is not None} for doc in found["documents"] for match in doc["matches"]]
        without_text = max(0, found["case_documents"] - found["searchable_documents"])
        notes = ["Exact words only: another spelling or an OCR misreading of them is not found."]
        if without_text:
            notes.append("%d document(s) have no stored text and were not searched." % without_text)
        shown = sum(doc["matches_shown"] for doc in found["documents"])
        summary = "%d occurrence(s) in %d document(s); %d hit(s) returned%s. %s" % (
            found["total_matches"], found["total_documents"], shown,
            "" if found["next_offset"] is None else " (next page: offset %d)" % found["next_offset"], " ".join(notes))
        return context.result("search_exact_words", {
            "available": True, "search": "exact_words", "words": found["query"],
            "total_occurrences": found["total_matches"], "total_documents": found["total_documents"],
            "returned_documents": found["returned_documents"], "offset": found["offset"],
            "next_offset": found["next_offset"], "case_documents": found["case_documents"],
            "searchable_documents": found["searchable_documents"], "documents_without_text": without_text,
            "results": results, "note": " ".join(notes)}, summary=summary)

    def run_cypher(query: str, params: dict[str, Any] | None = None, limit: int = 50) -> dict[str, Any]:
        if context.significant_scope:
            return scope_error("run_readonly_cypher", "Free-form case queries")
        repaired = repair_common_cypher(query)
        used_repair = repaired != query.strip()
        rows = run_readonly_cypher(repaired, case_id=context.case_id, params=params, limit=limit)
        data = {"rows": rows, "count": len(rows), "query": repaired, "repaired": used_repair}
        money = graph_money_query(repaired)
        if money:
            data["money_basis"] = GRAPH_MONEY_NOTE
        return context.result(
            "run_readonly_cypher",
            data,
            summary=(
                f"Read-only Cypher returned {len(rows)} row(s)"
                + (" after applying a safe syntax repair." if used_repair else ".")
                + (" " + GRAPH_MONEY_NOTE if money else "")
            ),
        )

    def get_timeline_events(
        event_types: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 25,
        cursor: str | None = None,
        additions_offset: int = 0,
        people: list[str] | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        words = list(dict.fromkeys((text or "").lower().split()))[:12]
        person_keys: list[str] | None = None
        filters: dict[str, Any] = {}
        if people:
            person_keys, unmatched, matched = [], [], []
            for asked in dict.fromkeys(p.strip() for p in people if p and p.strip()):
                rows = graph_service.search_nodes(query=asked, limit=5, case_id=context.case_id)
                exact = [r for r in rows if r.get("key") == asked]
                rows = exact or rows
                if context.allowed_entity_keys is not None:
                    rows = [r for r in rows if r.get("key") in context.allowed_entity_keys]
                if not rows:
                    unmatched.append(asked)
                    continue
                matched.append({"asked": asked, "entities": [{"key": r.get("key"), "name": r.get("name")}
                                                             for r in rows]})
                person_keys.extend(r["key"] for r in rows if r.get("key"))
            filters["people"] = {"matched": matched, "unmatched": unmatched}
            if not person_keys:
                return context.result(
                    "get_timeline_events",
                    {"events": [], "count": 0, "total": 0, "next_cursor": None, "filters": filters,
                     "investigator_additions": None,
                     "why_empty": "No entity in this case matches %s, so no timeline events were read. Check the "
                                  "spelling, or find the name with search_graph_entities."
                                  % ", ".join("'%s'" % u for u in unmatched)},
                    summary="No entity in this case matches %s, so no timeline events were read. Check the spelling "
                            "or search_graph_entities for the name." % ", ".join("'%s'" % u for u in unmatched))
        if words:
            filters["text_words"] = words
        page = timeline_service.get_timeline_page(
            person_keys=person_keys,
            text_words=words or None,
            event_types=event_types,
            start_date=start_date,
            end_date=end_date,
            case_id=context.case_id,
            limit=limit,
            cursor=cursor,
            entity_keys=(
                sorted(context.allowed_entity_keys)
                if context.allowed_entity_keys is not None
                else None
            ),
        )
        page = {**page, "events": [{**e, "source": "graph event"} for e in page.get("events") or []]}
        if filters:
            page["filters"] = filters
        # Investigator additions (timeline_entries: ledger payments, money trails, findings, phone records),
        # labelled by source, with their own total and page (agent-ledger D).
        additions = None
        if context.significant_scope:
            additions = {"available": False, "reason": "Investigator Timeline additions are case-wide; they are not "
                         "read inside an entity-limited scope."}
        else:
            try:
                from services.agent.ledger_reading_tools import timeline_additions
                left_out = {}
                with (context.ledger_session_factory or _financial_session)() as db:
                    items = timeline_additions(db, case_id=uuid.UUID(context.case_id), start_date=start_date,
                                               end_date=end_date, event_types=event_types, left_out=left_out)
                chunk = items[additions_offset:additions_offset + limit]
                nxt = additions_offset + limit if additions_offset + limit < len(items) else None
                additions = {"available": True, "total": len(items), "returned": len(chunk),
                             "offset": additions_offset, "next_offset": nxt, "items": chunk,
                             "left_out": left_out}
            except Exception:  # noqa: BLE001 - the graph events still answer; the additions say they were not read
                logger.exception("Timeline additions could not be read for case %s", context.case_id)
                additions = {"available": False, "reason": "Investigator Timeline additions could not be read; do "
                             "not treat the timeline as having none."}
        page["investigator_additions"] = additions
        note = None if context.significant_scope else phone_note()
        if note:
            page = {**page, "phone_note": note}
        added = (f" Investigator additions: {additions['returned']} of {additions['total']}."
                 if additions.get("available") else f" {additions['reason']}")
        return context.result(
            "get_timeline_events",
            page,
            summary=f"Loaded {page.get('count', 0)} of {page.get('total', page.get('count', 0))} graph timeline "
                    f"event(s).{added}" + (f" {note}" if note else ""),
        )

    def read_ledger_extra(tool_name: str, func_name: str, **kwargs) -> dict[str, Any]:
        """The agent-ledger readers (services.agent.ledger_reading_tools): case from the run, read-only session."""
        if context.significant_scope:
            return scope_error(tool_name, "Financial analysis")
        from services.agent import ledger_reading_tools as LR
        from services.agent import brokerage_tools as BT
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                reader = getattr(LR, func_name, None) or getattr(BT, func_name)
                data = reader(db, case_id=uuid.UUID(context.case_id), **kwargs)
        except ValueError as exc:
            return context.result(tool_name, {"available": False, "reason": str(exc)},
                                  summary="That could not be read: %s No partial result was returned." % str(exc),
                                  status="error", error=str(exc))
        except Exception:
            logger.exception("Agent ledger reader %s failed for case %s", func_name, context.case_id)
            return context.result(tool_name, {"available": False, "reason": "This ledger record is temporarily "
                                  "unavailable. Retry; no partial result was returned."},
                                  summary="Unavailable; no partial result was returned.", status="error",
                                  error="The ledger could not be read.")
        if not data.get("available"):
            return context.result(tool_name, data, summary=str(data.get("reason")), status="error",
                                  error=str(data.get("reason")))
        summary = f"Read {data['returned']} of {data['total']}."
        if data.get("why_empty"):
            summary += " " + str(data["why_empty"])
        behind = data.get("open_judgement_calls")
        if behind:
            summary += " " + behind["sentence"]
        return context.result(tool_name, data, summary=summary)

    def _phones_around(db, items) -> dict[str, Any]:
        """What the phones hold in the week before the returned payments (services.agent.phones_around_payments).
        A failure is said in the result, never hidden, and never fails the ledger read."""
        from services.agent import phones_around_payments as PA
        try:
            got = PA.around(db.connection(), uuid.UUID(context.case_id), items)
        except Exception:  # noqa: BLE001
            logger.warning("Phones-around read failed for case %s", context.case_id, exc_info=True)
            return {"around_on_phones": {"available": False, "sentence": "The phones around these payments could "
                    "not be counted just now; read them with phone_messages for the payment days."}}
        return {"around_on_phones": got} if got else {}

    def _around_words(data) -> str:
        sentence = (data.get("around_on_phones") or {}).get("sentence")
        return (" " + sentence) if sentence else ""

    def read_ledger(tool_name: str, *, view: str, **kwargs) -> dict[str, Any]:
        if context.significant_scope:
            return scope_error(tool_name, "Financial analysis")
        from services.agent.financial_ledger_tools import kept_read_financial_ledger
        try:
            filters = {}
            for key in ("currency", "source_document_id", "direction", "search", "search_mode", "minimum_minor",
                        "maximum_minor"):
                value = kwargs.pop(key, None)
                if value is not None and value != "":
                    filters[key] = str(value)
            if "search" not in filters:
                filters.pop("search_mode", None)
            for key in ("payment_ids", "sort"):
                value = kwargs.pop(key, None)
                if value:
                    filters[key] = value
            categories = kwargs.pop("categories", None)
            if categories:
                filters["analysis_categories"] = categories
            # These are sessions opened for reading, never the caller's write
            # transaction. Closing them rolls back; no import/edit is performed.
            with (context.ledger_session_factory or _financial_session)() as db:
                from services.phone import money_presence
                presence = money_presence.presence(db.connection(), uuid.UUID(context.case_id))
                if not presence["has_financial_evidence"]:
                    # 07 section 8, SA-7: a phones-only case has no financial evidence; never "0 payments".
                    reason = money_presence.NO_FINANCIAL_EVIDENCE + (
                        " The case's phones can still be read with the phone tools." if presence["phones"] else "")
                    return context.result(tool_name, {"schema": "loupe.agent.financial_ledger/1",
                        "case_id": context.case_id, "available": False, "applied": False,
                        "no_financial_evidence": True, "reason": reason, "total_matching": None, "returned": 0},
                        summary=reason)
                data = kept_read_financial_ledger(db, case_id=uuid.UUID(context.case_id),
                    view=view, filters=filters or None, ledger_cache=context.ledger_cache, **kwargs)
                outside = _statements_outside_ledger(db, context.case_id) if data.get("available") is True else None
                if view == "transactions" and data.get("available") is True and data.get("items"):
                    data = {**data, **_phones_around(db, data["items"])}
                if outside is not None:
                    data = {**data, "coverage": {**(data.get("coverage") or {}), "statements_outside_ledger": outside}}
        except ValueError as exc:
            return context.result(tool_name,
                {"available": False, "applied": False, "reason": str(exc)},
                summary="The financial scope could not be read. No partial analysis was returned.",
                status="error", error=str(exc))
        except Exception:
            logger.exception("Agent ledger read failed for case %s", context.case_id)
            return context.result(tool_name,
                {"available": False, "applied": False, "reason": "Imported transactions are temporarily unavailable. Retry this analysis; graph records are not a substitute."},
                summary="Imported transaction analysis is unavailable; no partial result was returned.",
                status="error", error="The imported transaction ledger could not be read.")
        available = data.get("available") is True
        summary = (
            f"Read {data.get('returned', 0)} of {data.get('total_matching', 0)} matching {view}; "
            + ledger_population_words(data)
            + (" " + data["coverage"]["why_not_verified"]
               if not data.get("totals") and (data.get("coverage") or {}).get("why_not_verified") else "")
            + _around_words(data)
            if available else str(data.get("reason") or "The complete financial scope is unavailable.")
        )
        return context.result(tool_name, data, summary=summary,
            status="success" if available else "error",
            error=None if available else str(data.get("reason") or "Financial analysis unavailable."))

    def get_financial_transactions(mode="transactions", entity_keys=None, records="transactions", searches=None,
                                   **kwargs) -> dict[str, Any]:
        if context.significant_scope:
            return scope_error("get_financial_transactions", "Financial analysis")
        if searches:
            asked = list(dict.fromkeys(x for x in ([kwargs.pop("search", "")] + list(searches)) if x and x.strip()))
            if len(asked) > MAX_MANY:
                raise ValueError("At most %d searches in one call; this call gave %d." % (MAX_MANY, len(asked)))
            parts = []
            for one in asked:
                part = get_financial_transactions(mode=mode, entity_keys=entity_keys, records=records, search=one,
                                                  **kwargs)
                parts.append({"search": one, "summary": part.get("summary"), "status": part.get("status"),
                              "error": part.get("error"), **(part.get("data") or {})})
            return context.result("get_financial_transactions", {"searches": parts},
                summary="Read %d searches: %s" % (len(parts), " | ".join(
                    "'%s': %s" % (p["search"], p.get("summary") or "") for p in parts)))
        if mode == "intelligence":
            # Preserve the separate contextual graph reader without claiming it
            # is the imported ledger or silently ignoring ledger-specific filters.
            unsupported = {k: v for k, v in kwargs.items() if v not in (None, "", [], 0)
                and k not in ("start_date", "end_date", "categories", "limit", "population")}
            if unsupported or records != "transactions":
                return context.result("get_financial_transactions", {"available": False},
                    summary="Graph intelligence does not support those ledger filters.", status="error",
                    error="Use transactions mode for imported payment filters and complete analysis.")
            def iso(value):
                return value.isoformat() if isinstance(value, date) else value
            data = financial_service.get_financial_transactions(case_id=context.case_id,
                start_date=iso(kwargs.get("start_date")), end_date=iso(kwargs.get("end_date")),
                categories=kwargs.get("categories"), mode="intelligence")
            transactions = _filter_transactions(data.get("transactions") or [],
                entity_keys=entity_keys, limit=kwargs.get("limit", 50))
            return context.result("get_financial_transactions",
                {**data, "transactions": transactions, "returned": len(transactions),
                 "dataset_source": "graph_intelligence", "complete_imported_ledger": False,
                 "money_basis": GRAPH_MONEY_NOTE,
                 "limitation": "Contextual graph records only; not a complete imported transaction analysis."},
                summary=f"Loaded {len(transactions)} contextual financial intelligence records, separately from imported payments.")
        if entity_keys:
            return context.result("get_financial_transactions", {"available": False},
                summary="Choose ledger accounts to filter imported payments.", status="error",
                error="Graph entity keys cannot filter the imported ledger. Get account_ids from get_financial_coverage, then retry.")
        exact = bool(kwargs.pop("exact", False))
        if (records == "transactions" and not exact and (kwargs.get("search") or "").strip()
                and (kwargs.get("search_mode") or "terms") == "terms"):
            return ranked_ledger(kwargs.pop("search").strip(), **kwargs)
        return read_ledger("get_financial_transactions", view=records, **kwargs)

    def ranked_ledger(search: str, **kwargs) -> dict[str, Any]:
        """A ledger search by meaning and loose words (lx-searchfix A): the case search ranks the case's ledger rows
        for the words; the ledger read returns those rows, best first, with the other filters applied, their
        corrected values and citations. Ranked rows are not a filter, so no totals are given for them; the rows
        holding every word as written are counted and totalled beside them (``exact_words``)."""
        tool = "get_financial_transactions"
        kwargs.pop("search_mode", None)
        kwargs.pop("sort", None)
        from services.case_search import service as CS
        notes: list[str] = []
        ids: list[str] = []
        ranking: dict[str, Any] = {}
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                r = CS.ranked(db.connection(), context.case_id, search, kinds=("ledger",), areas=("ledger",),
                              date_from=kwargs.get("start_date"), date_to=kwargs.get("end_date"),
                              rank=LEDGER_RANK)
            for c in r["candidates"]:
                cite = c.get("cite") or ""
                if c.get("area") == "ledger" and cite.startswith("txn://"):
                    ids.append(cite[len("txn://"):].split("#", 1)[0])
            notes += [n for n in r["notes"] if n]
            ranking = {"reranked": bool(r["ranking"].get("reranked")), "model": r["ranking"].get("model"),
                       "meaning_search": r["meaning_search"], "searched": r["searched"]}
        except Exception as exc:  # noqa: BLE001 - the words as written still answer, and the result says so
            logger.warning("Ranked ledger search failed for case %s", context.case_id, exc_info=True)
            notes.append("The search by meaning and loose words failed (%s); only rows holding every word as "
                         "written are listed." % str(exc)[:160])
            return read_ledger(tool, view="transactions", search=search, search_mode="terms", **kwargs)
        ids = list(dict.fromkeys(ids))
        exact_kwargs = dict(kwargs, offset=0, limit=1, expected_revision=None)
        exact_part = read_ledger(tool, view="transactions", search=search, search_mode="terms", **exact_kwargs)
        ed = exact_part.get("data") or {}
        exact_words = {"search": search, "total_matching": ed.get("total_matching"), "totals": ed.get("totals"),
                       "revision": ed.get("revision"),
                       "note": "Rows holding every word as written; read them with exact=true. These totals cover "
                               "those rows only." if ed.get("available") else ed.get("reason")}
        if not ids:
            data = {"available": True, "search": {"text": search, "how": "meaning and loose words", **ranking},
                    "total_matching": 0, "returned": 0, "offset": 0, "next_offset": None, "has_more": False,
                    "items": [], "exact_words": exact_words, "notes": notes,
                    "why_empty": "No ledger row matched '%s' by meaning or by its words in any form%s." % (
                        search, " (meaning search was unavailable)" if not ranking.get("meaning_search") else "")}
            return context.result(tool, data, summary=data["why_empty"])
        part = read_ledger(tool, view="transactions", payment_ids=ids, sort="given", **kwargs)
        data = dict(part.get("data") or {})
        if part.get("status") != "success" or not data.get("available"):
            return part
        rows = data.get("items") or []
        found = data.get("total_matching") or 0
        data.update({
            "search": {"text": search, "how": "meaning and loose words, best first", "candidates": len(ids), **ranking},
            "totals": None, "exact_words": exact_words,
            "totals_note": ("A ranked search is not a filter: it gives no totals. The rows holding every word as "
                            "written total %s (exact_words). For other sums, filter exactly: exact=true, or "
                            "search_mode boolean." % ("nothing" if not exact_words["total_matching"] else
                                                      "as exact_words shows")),
            "notes": notes + ["%d ledger rows found by meaning or by their words, %d of them inside the other "
                              "filters, best first. Read the next page (next_offset, revision) before concluding a "
                              "row is absent." % (len(ids), found)],
        })
        filters = dict(data.get("filters") or {})
        filters.pop("payment_ids", None)
        data["filters"] = dict(filters, search=search, search_how="meaning and loose words")
        summary = "Found %d ledger rows for '%s' by meaning and loose words, best first; showing %d from %d. %d rows " \
                  "hold every word as written (exact_words)." % (found, search, len(rows), data.get("offset") or 0,
                                                                 exact_words["total_matching"] or 0)
        summary += _around_words(data)
        return context.result(tool, data, summary=summary)

    def analyze_financial_transactions(group_by="account", **kwargs) -> dict[str, Any]:
        return read_ledger("analyze_financial_transactions", view="groups", group_by=group_by, **kwargs)

    def get_financial_coverage(**kwargs) -> dict[str, Any]:
        return read_ledger("get_financial_coverage", view="coverage", **kwargs)

    def read_phones(tool_name: str, func_name: str, module: str = "phone_tools", **kwargs) -> dict[str, Any]:
        """Read-only phone tools (07 section 7.1). The case id is the run's, never the model's."""
        if context.significant_scope:
            return scope_error(tool_name, "Phone analysis")
        import importlib
        phone_tools = importlib.import_module("services.agent.%s" % module)
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                data = getattr(phone_tools, func_name)(db.connection(), uuid.UUID(context.case_id), **kwargs)
                # The run record names the phone generation read, from the same snapshot (agent-record A).
                from services.agent.run_record import phone_generation
                generation = phone_generation(db.connection(), context.case_id)
        except ValueError as exc:
            return context.result(tool_name, {"available": False, "reason": str(exc)},
                summary=str(exc), status="error", error=str(exc))
        except Exception:
            logger.exception("Agent phone read failed for case %s", context.case_id)
            return context.result(tool_name, {"available": False,
                "reason": "The phones could not be read just now. Retry; nothing partial was returned."},
                summary="The phones could not be read; no partial result was returned.", status="error",
                error="The phone records could not be read.")
        if data.get("available") is False:
            return {**context.result(tool_name, data, summary=str(data.get("reason"))), "phone_generation": generation}
        # A person read through a suggested phone (no person linked one) says so first (lx-agentfit C).
        subjects = [data.get("subject")] + list(data.get("subjects") or [])
        links = [s["link"]["words"] for s in subjects if isinstance(s, dict) and isinstance(s.get("link"), dict)]
        summary = " ".join(x for x in (*links, data.get("coverage"), data.get("limitation"),
                                       data.get("unconfirmed_sentence"), data.get("group_sentence"),
                                       data.get("other_identities_sentence")) if x)
        return {**context.result(tool_name, data, summary=summary or "Read the phones."), "phone_generation": generation}

    def read_casework(tool_name: str, func_name: str, **kwargs) -> dict[str, Any]:
        """Casework and dossiers with their links cited (07 6.4 item 15, CO-11). The case id is the run's."""
        if context.significant_scope:
            return scope_error(tool_name, "Casework and dossier reading")
        from services.agent import casework_tools
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                data = getattr(casework_tools, func_name)(db, uuid.UUID(context.case_id), **kwargs)
        except ValueError as exc:
            return context.result(tool_name, {"available": False, "reason": str(exc)},
                summary=str(exc), status="error", error=str(exc))
        except Exception:
            logger.exception("Agent casework read failed for case %s", context.case_id)
            return context.result(tool_name, {"available": False,
                "reason": "The casework could not be read just now. Retry; nothing partial was returned."},
                summary="The casework could not be read; no partial result was returned.", status="error",
                error="The casework could not be read.")
        if data.get("available") is False:
            return context.result(tool_name, data, summary=str(data.get("reason")))
        summary = " ".join(x for x in (data.get("coverage"), data.get("limitation")) if x)
        return context.result(tool_name, data, summary=summary or "Read the casework.")

    def read_case_material(tool_name: str, func_name: str, **kwargs) -> dict[str, Any]:
        """Evidence files, interviews and transcripts, dossiers, theories, the Significant layer and reports
        (services.agent.case_material_tools). The case id is the run's; the session is read-only."""
        if context.significant_scope and func_name != "significant_layer":
            return scope_error(tool_name, "Reading this case material")
        from services.agent import case_material_tools as CM
        if func_name == "significant_layer":
            kwargs["names"] = lambda keys: _lookup_entity_names_and_kinds(context.case_id, keys)
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                data = getattr(CM, func_name)(db, uuid.UUID(context.case_id), **kwargs)
        except ValueError as exc:
            return context.result(tool_name, {"available": False, "reason": str(exc)},
                summary=str(exc), status="error", error=str(exc))
        except Exception:
            logger.exception("Agent case material read %s failed for case %s", func_name, context.case_id)
            return context.result(tool_name, {"available": False,
                "reason": "This could not be read just now. Retry; nothing partial was returned."},
                summary="This could not be read; no partial result was returned.", status="error",
                error="The case material could not be read.")
        if data.get("available") is False:
            return context.result(tool_name, data, summary=str(data.get("reason")))
        summary = " ".join(str(x) for x in (data.get("coverage"), data.get("limitation")) if x)
        return context.result(tool_name, data, summary=summary or "Read the case material.")

    def read_tool_result_page(result_id: str, path: list[str | int] | None = None, offset: int = 0) -> dict[str, Any]:
        from services.agent.model_payloads import MAX_MESSAGE_CHARS, page_for_model, sequence_paths
        # A re-read's own id names the result it was read from (the digest of a re-read points at the re-read; live
        # runs cd778814, d091677f and b1b87209 on 10-11 Nov each spent 9-12 of 28 calls reading the newest re-read
        # of a result they had already read). Every read is of that first result, and is counted against it.
        source = context.reread_source.get(result_id, result_id)
        view = context.model_views.get(source) or context.model_views.get(result_id)
        if view is None:
            return context.result("read_tool_result_page", {"error": "No result with that id in this run."},
                summary="That result is not in this run; repeat the original tool call.", status="error",
                error="Unknown result_id.")
        budget = (context.page_budget_chars or MAX_MESSAGE_CHARS) - 2_000
        if path is None:
            # A whole result read again once is enough (lx-agentfit B: the demo's Q4 spent 13 calls in a row reading
            # results again). A second whole read of the same result is refused with its digest and a pointer to the
            # working notes, so the run spends its calls on new evidence.
            from services.agent import fit
            if context.rereads.get(source, 0) >= 1:
                from services.agent.lean_history import digest_payload
                digest = digest_payload({"result_id": source, "summary": None, "data": view.get("data"),
                                         "artifact": view.get("artifact")}) or {}
                digest.pop("note", None)
                notes = fit.on("B")
                out = context.result("read_tool_result_page", {"not_read_again": source, "digest": digest,
                    **({"working_notes": len(context.working_notes)} if notes else {})},
                    summary=(f"Result {source} was already read again in full in this run; it is not sent a third "
                             "time. Use its digest here"
                             + (", the facts in your working notes (record_working_notes)," if notes else ",")
                             + " or read one part of it with a path from its _paging note."))
                context.reread_source[out["result_id"]] = source
                return out
            context.rereads[source] = context.rereads.get(source, 0) + 1
            # A digest's result read again: whole when it fits this message's budget, otherwise a stated page.
            page = page_for_model(view, budget_chars=budget, result_id=source)
            out = context.result("read_tool_result_page", {"page_of": source, **page},
                summary=(f"Read result {source} again" + (" in part; _paging states what is not shown."
                                                             if page.get("_paging") else " in full.")
                         + (" Note the facts you will use with record_working_notes: it is not sent again in full."
                            if fit.on("B") else "")))
            context.reread_source[out["result_id"]] = source
            return out
        path = list(path)
        asked = list(path)
        fixed = None
        from services.agent import fit
        if fit.on("T"):
            # A path copied from a digest (its not_in_digest list) or with a list position as text names the same
            # part of the stored result (lx-agentfit T: 6 recorded page reads failed on these two alone).
            mended = [int(p) if isinstance(p, str) and p.isdigit() else p for p in path]
            if mended and mended[0] == "not_in_digest":
                mended = ["data", *mended[1:]]
            if mended != path:
                fixed, path = mended, mended
        if fit.on("R") and path and path[-1] == "rows":
            # A list sent as a table (model_payloads.compact_for_model) is paged by the list's own path.
            fixed = path = path[:-1]
        try:
            page = page_for_model(view, budget_chars=budget, result_id=source, offset=offset, path=path)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            saved_data = view.get('data') if isinstance(view.get('data'), dict) else {}
            details = saved_data.get('metadata_details') or {}
            details = details if isinstance(details, dict) else {}
            if (list(path[:2]) == ['data', 'metadata'] and len(path) > 2
                    and path[2] in details.get('omitted_fields', []) and details.get('read_full_metadata')):
                return context.result('read_tool_result_page', {
                    'page_of': result_id, 'requested_content_returned': False,
                    'reason': 'This artifact read deliberately omitted verbose audit receipts. The saved content is still available.',
                    'next_read': {'tool': 'read_artifact', **details['read_full_metadata']}},
                    summary='Use the exact read_artifact arguments in next_read to retrieve the full metadata. '
                            'This is an explicit continuation, not missing source material.')
            # A wrong path is answered with the right one, whatever the fit switches (lx-agentfit B: 4 demo page reads
            # named a path the result does not have; lx-deepinvest 17 Nov: run defb0282 on live, switches B and T
            # off, stopped with no answer after three wrong-path errors tripped the stall guard). The path without its
            # "data" or "artifact" root is read at that root; otherwise the first page of the result's largest part
            # is read, with the parts that can be read by page listed.
            fixed = None
            options = sequence_paths(view)
            for root in ("data", "artifact"):
                candidate = [root, *path]
                if path and path[0] != root and any(p == candidate for p, _ in options):
                    fixed = candidate
                    break
            if fixed is None:
                said = (f"The result has no part at {'/'.join(map(str, path))} (nothing named {exc})."
                        if isinstance(exc, KeyError) else (str(exc) or "That path is not in the result."))
                if not options or any(p == path for p, _ in options):
                    # Nothing to page, or the path is right and the offset is not: said as it is.
                    return context.result("read_tool_result_page", {"error": said, "wrong_path": path,
                        "paths": [dict(path=p, items=n) for p, n in options[:20]]},
                        summary=said + (" Use one of the parts listed in paths with an offset inside it." if options
                                        else " Nothing in this result is read by page; read it whole without a path."),
                        status="error", error=said)
                fixed, offset = options[0][0], 0
                paths = [dict(path=p, items=n) for p, n in options[:20]]
                page = page_for_model(view, budget_chars=budget, result_id=source, offset=0, path=fixed)
                note = page["_paging"][0]
                key = (source, tuple(note["path"]), 0)
                if key in context.page_reads:
                    return context.result("read_tool_result_page", {"wrong_path": path, "reason": said,
                        "paths": paths}, summary=(f"{said} Its first page at {'/'.join(map(str, fixed))} was already "
                        "read in this run. The parts that can be read by page are listed in paths; call again with "
                        "one of them and the offset after what you have read."))
                context.page_reads.add(key)
                out = context.result("read_tool_result_page", {"page_of": source, **page, "wrong_path": path,
                    "path_used": fixed, "paths": paths},
                    summary=(f"{said} Read instead {note.get('unit', 'items')} 0 to {note['returned'] - 1} of "
                             f"{note['total']} at {'/'.join(map(str, fixed))}, its largest part; {note['remaining']} "
                             "remain. Other parts that can be read by page are listed in paths."))
                context.reread_source[out["result_id"]] = source
                return out
            page = page_for_model(view, budget_chars=budget, result_id=source, offset=offset, path=fixed)
        note = page["_paging"][0]
        where = "/".join(map(str, note["path"]))
        key = (source, tuple(note["path"]), int(note["offset"]))
        if key in context.page_reads:
            # The same page of the same result again returns the same records: refused with what that read covered.
            out = context.result("read_tool_result_page", {"not_read_again": source, "path": note["path"],
                "offset": note["offset"], "total": note["total"], "remaining": note["remaining"]},
                summary=(f"Items {note['offset']} to {note['offset'] + note['returned'] - 1} of {note['total']} at "
                         f"{where} of result {source} were already read in this run; they are not sent again. "
                         + (f"{note['remaining']} remain from offset {note['offset'] + note['returned']}."
                            if note["remaining"] else "Nothing else remains at that path.")))
            context.reread_source[out["result_id"]] = source
            return out
        context.page_reads.add(key)
        out = context.result("read_tool_result_page", {"page_of": source, **page,
                                                       **({"path_used": fixed} if fixed else {})},
            summary=(f"Read {note.get('unit', 'items')} {note['offset']} to {note['offset'] + note['returned'] - 1} of {note['total']} "
                     f"at {where}; {note['remaining']} remain."
                     + (f" The path is {fixed}, not {asked}." if fixed else "")))
        context.reread_source[out["result_id"]] = source
        return out

    def read_question(tool_name: str, func_name: str, **kwargs) -> dict[str, Any]:
        """Question-shaped tools built from the simple ones (services.agent.question_tools). Read only."""
        if context.significant_scope:
            return scope_error(tool_name, "This check")
        from services.agent import question_tools as QT
        try:
            with (context.ledger_session_factory or _financial_session)() as db:
                data = getattr(QT, func_name)(db, uuid.UUID(context.case_id), **kwargs)
        except ValueError as exc:
            return context.result(tool_name, {"available": False, "reason": str(exc)},
                summary=str(exc), status="error", error=str(exc))
        except Exception:
            logger.exception("Agent question tool %s failed for case %s", func_name, context.case_id)
            return context.result(tool_name, {"available": False,
                "reason": "This could not be read just now. Retry; nothing partial was returned."},
                summary="This could not be read; no partial result was returned.", status="error",
                error="The case could not be read.")
        if data.get("available") is False:
            return context.result(tool_name, data, summary=str(data.get("reason")))
        summary = " ".join(str(x) for x in (data.get("coverage"), data.get("limitation")) if x)
        return context.result(tool_name, data, summary=summary or "Read the case.")

    def record_working_notes(facts: list[dict[str, Any]]) -> dict[str, Any]:
        """The agent's own notes: facts it established, each with the citation it rests on. Never a finding of
        anyone's; kept in the run only (lx-agentfit B)."""
        from services.agent import fit
        added = []
        refused = 0
        for item in facts or []:
            item = item.model_dump() if hasattr(item, "model_dump") else (item or {})
            fact = str(item.get("fact") or "").strip()
            if not fact:
                continue
            if fit.on("N") and sum(len(n["fact"]) for n in context.working_notes) + len(fact[:600]) > NOTES_MAX_CHARS:
                refused += 1
                continue
            note = {"n": len(context.working_notes) + 1, "fact": fact[:600],
                    "cite": str(item.get("cite") or "").strip()[:300] or None,
                    "result_id": str(item.get("result_id") or "").strip() or None}
            context.working_notes.append(note)
            added.append(note)
        # No result_id: the message is never digested or re-sent as a pointer, so every note stays in full.
        full = (" %d fact(s) were not noted: the notes are full (%d characters). Keep only facts the answer will use."
                % (refused, NOTES_MAX_CHARS)) if refused else ""
        return {"status": "success",
                "summary": ("Noted %d fact(s); %d in your working notes. They stay in full in this conversation; "
                            "they are your working, not a finding." % (len(added), len(context.working_notes)) + full),
                "data": {"noted": added, "label": "The agent's working notes, not confirmed by a person."}}

    def _deep():
        return context.deep_plan

    def deep_checklist() -> dict[str, Any]:
        from services.agent import deep_investigation as D
        plan = _deep()
        if plan is None:
            return {"status": "error", "error": "This is not a deep investigation run.", "summary": "No checklist."}
        p = D.progress(plan)
        return {"status": "success", "summary": "%d of %d checklist items closed; %d notes." % (p["closed"], p["total"],
                                                                                              p["notes"]),
                "data": p}

    def deep_mark(updates: list[dict[str, Any]]) -> dict[str, Any]:
        from services.agent import deep_investigation as D
        plan = _deep()
        if plan is None:
            return {"status": "error", "error": "This is not a deep investigation run.", "summary": "No checklist."}
        got = D.mark(plan, [u.model_dump() if hasattr(u, "model_dump") else u for u in updates])
        p = D.progress(plan)
        return {"status": "success", "summary": "%d marked, %d refused; %d of %d items closed." % (
            len(got["applied"]), len(got["refused"]), p["closed"], p["total"]), "data": {**got, "progress": p}}

    def deep_notebook_add(notes: list[dict[str, Any]]) -> dict[str, Any]:
        from services.agent import deep_investigation as D
        plan = _deep()
        if plan is None:
            return {"status": "error", "error": "This is not a deep investigation run.", "summary": "No notebook."}
        got = D.notebook_add(plan, [n.model_dump() if hasattr(n, "model_dump") else n for n in notes])
        return {"status": "success", "summary": "Noted %d; %d in the notebook; %d refused." % (
            got["added"], got["total"], len(got["refused"])), "data": got}

    def deep_notebook_read(item: str | None = None, offset: int = 0) -> dict[str, Any]:
        from services.agent import deep_investigation as D
        plan = _deep()
        if plan is None:
            return {"status": "error", "error": "This is not a deep investigation run.", "summary": "No notebook."}
        got = D.notebook_read(plan, item, offset)
        return {"status": "success", "summary": "%d of %d notes." % (got["returned"], got["total"]), "data": got}

    def get_map_locations(
        entity_types: list[str] | None = None,
        entity_keys: list[str] | None = None,
        place: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        locations = geo_service.get_entities_with_locations(
            entity_types=entity_types,
            case_id=context.case_id,
            entity_keys=(
                sorted(context.allowed_entity_keys)
                if context.allowed_entity_keys is not None
                else None
            ),
        )
        keys = set(entity_keys or [])
        if keys:
            locations = [location for location in locations if location.get("key") in keys]
        # Counted over every mapped place, not one page: an answer counting "places in Spain" from the first 50 of
        # a case's places said 17 where the map shows 33 (lx-agentlive coverage, 8 Nov 2026).
        countries = _map_countries(locations)
        wanted = (place or "").strip().casefold()
        if wanted:
            locations = [location for location in locations if wanted in _map_place_text(location)]
        # A stable order, so pages by offset neither skip nor repeat a place.
        locations = sorted(locations, key=lambda location: str(location.get("key") or ""))
        total = len(locations)
        page = locations[offset:offset + limit]
        more = offset + len(page) < total
        note = None if context.significant_scope else phone_note("Phone location points")
        # Each place says its kind (services.map_point_kind): these pins come from looking up written words, so an
        # answer must never present one as where the evidence records someone or something was.
        from services import map_point_kind
        by_kind = map_point_kind.counts(locations)
        kind_note = map_point_kind.graph_kind_note(by_kind)
        return context.result(
            "get_map_locations",
            {"locations": page, "count": len(page), "total": total, "returned": len(page), "offset": offset,
             "has_more": more, "next_offset": offset + len(page) if more else None,
             "places_by_country": countries, "by_point_kind": by_kind, "point_kind_note": kind_note,
             **({"place": place} if wanted else {}),
             **({"phone_note": note} if note else {})},
            summary=(f"Loaded {len(page)} of {total} mapped location(s)" + (f" matching '{place}'" if wanted else "")
                     + (f"; {total - offset - len(page)} more from offset {offset + len(page)}." if more else ".")
                     + f" {kind_note}"
                     + (f" {note}" if note else "")),
        )

    def build_graph_artifact(
        node_keys: list[str] | None = None,
        title: str | None = None,
        depth: int = 0,
        mode: Literal[
            "selected_subgraph",
            "entity_neighborhood",
            "transaction_only",
            "transactions_plus_accounts",
            "transaction_flow",
            "shortest_paths",
        ] = "selected_subgraph",
        node_types: list[str] | None = None,
        relationship_types: list[str] | None = None,
        query: str | None = None,
        params: dict[str, Any] | None = None,
        source_result_ids: list[str] | None = None,
        max_nodes: int = 75,
        max_relationships: int = 200,
        include_bridge_nodes: bool = True,
    ) -> dict[str, Any]:
        keys = list(dict.fromkeys(node_keys or []))
        if context.allowed_entity_keys is not None:
            keys = [key for key in keys if key in context.allowed_entity_keys]
        source_graphs: list[dict[str, Any]] = []
        source_count = 0

        for result_id in list(dict.fromkeys(source_result_ids or []))[:12]:
            payload = context.result_store.get(result_id)
            if payload is None:
                continue
            extracted_graph, extracted_keys = _extract_graph_selection(payload)
            if extracted_graph.get("nodes") or extracted_graph.get("links"):
                source_graphs.append(extracted_graph)
            for key in extracted_keys:
                if (
                    key not in keys
                    and (
                        context.allowed_entity_keys is None
                        or key in context.allowed_entity_keys
                    )
                ):
                    keys.append(key)
            source_count += 1

        query_rows: list[dict[str, Any]] = []
        repaired_query: str | None = None
        if query and query.strip() and context.significant_scope:
            return scope_error("build_graph_artifact", "Query-backed graph building")
        if query and query.strip():
            try:
                repaired_query = repair_common_cypher(query)
                query_rows = run_readonly_cypher(
                    repaired_query,
                    case_id=context.case_id,
                    params=params,
                    limit=max_nodes,
                )
                extracted_graph, extracted_keys = _extract_graph_selection(query_rows)
                if extracted_graph.get("nodes") or extracted_graph.get("links"):
                    source_graphs.append(extracted_graph)
                for key in extracted_keys:
                    if key not in keys:
                        keys.append(key)
            except (UnsafeCypherError, ValueError) as exc:
                return context.result(
                    "build_graph_artifact",
                    {"error": str(exc)},
                    summary=f"Graph artifact query rejected: {exc}",
                    status="error",
                    error=str(exc),
                )

        if mode == "transaction_only":
            if keys:
                graph = _filter_graph(
                    _transaction_flow_graph(
                        context.case_id,
                        node_keys=keys,
                        neighbor_types=[],
                        relationship_types=relationship_types,
                        limit=max_nodes,
                    ),
                    node_types=["Transaction"],
                    relationship_types=relationship_types,
                    include_bridge_nodes=False,
                    focus_keys=keys,
                    max_nodes=max_nodes,
                    max_relationships=max_relationships,
                )
            else:
                graph = _query_nodes_graph(
                    context.case_id,
                    keys,
                    ["Transaction"],
                    max_nodes,
                )
        elif mode == "transactions_plus_accounts":
            graph = _transaction_flow_graph(
                context.case_id,
                node_keys=keys,
                neighbor_types=["Account"],
                relationship_types=relationship_types,
                limit=max_nodes,
            )
        elif mode == "transaction_flow":
            graph = _transaction_flow_graph(
                context.case_id,
                node_keys=keys,
                neighbor_types=node_types or ["Account", "Organization", "Person"],
                relationship_types=relationship_types,
                limit=max_nodes,
            )
        elif mode == "shortest_paths":
            graph = _shortest_path_graph(context.case_id, keys, max(1, depth or 1))
        elif mode == "entity_neighborhood" and keys and depth > 0:
            graph = graph_service.expand_nodes(keys, depth=depth, case_id=context.case_id)
        elif keys:
            graph = _merge_graphs(*source_graphs)
            if depth > 0:
                graph = _merge_graphs(graph, graph_service.expand_nodes(keys, depth=depth, case_id=context.case_id))
            else:
                graph = _merge_graphs(
                    graph,
                    _selected_subgraph(
                        context.case_id,
                        node_keys=keys,
                        relationship_types=relationship_types,
                        limit=max_nodes,
                        max_relationships=max_relationships,
                    ),
                )
        else:
            graph = _merge_graphs(*source_graphs)
            if not graph.get("nodes"):
                graph = graph_service.get_graph_structure(
                    context.case_id,
                    limit=max_nodes,
                    sort_by="degree",
                    entity_keys=(
                        sorted(context.allowed_entity_keys)
                        if context.allowed_entity_keys is not None
                        else None
                    ),
                )
        if source_graphs and mode in {"transactions_plus_accounts", "transaction_flow", "shortest_paths", "entity_neighborhood"}:
            graph = _merge_graphs(*source_graphs, graph)
        if mode != "transaction_only":
            graph = _filter_graph(
                graph,
                node_types=node_types,
                relationship_types=relationship_types,
                include_bridge_nodes=include_bridge_nodes,
                focus_keys=keys,
                max_nodes=max_nodes,
                max_relationships=max_relationships,
            )
        graph = scoped_graph(graph)
        graph = _compact_graph(graph)
        artifact = _artifact(
            "graph",
            title or "Agent graph",
            graph,
            {
                "mode": mode,
                "depth": depth,
                "node_count": len(graph.get("nodes") or []),
                "relationship_count": len(graph.get("links") or []),
                "node_types": node_types or [],
                "relationship_types": relationship_types or [],
                "max_nodes": max_nodes,
                "max_relationships": max_relationships,
                "include_bridge_nodes": include_bridge_nodes,
                "source_result_ids": list(source_result_ids or []),
                "source_result_count": source_count,
                "query": repaired_query,
                "query_row_count": len(query_rows),
            },
        )
        return context.result(
            "build_graph_artifact",
            {"artifact_id": artifact["id"], "summary": artifact["metadata"]},
            summary=f"Built graph artifact with {_graph_counts(graph)}.",
            artifact=artifact,
        )

    def build_table_artifact(query: str, title: str | None = None, params: dict[str, Any] | None = None, limit: int = 50) -> dict[str, Any]:
        if context.significant_scope:
            return scope_error("build_table_artifact", "Query-backed table building")
        repaired = repair_common_cypher(query)
        rows = run_readonly_cypher(repaired, case_id=context.case_id, params=params, limit=limit)
        rows = _enrich_table_rows_with_entity_names(context.case_id, rows)
        artifact = _artifact(
            "table",
            title or "Agent table",
            {"columns": _columns_from_rows(rows), "rows": rows},
            {"row_count": len(rows), "query": repaired, "repaired": repaired != query.strip()},
        )
        return context.result(
            "build_table_artifact",
            {"artifact_id": artifact["id"], "row_count": len(rows)},
            summary=f"Built table artifact with {len(rows)} row(s).",
            artifact=artifact,
        )

    def build_table_artifact_from_rows(
        rows: list[dict[str, Any]],
        title: str | None = None,
        columns: list[TableColumnArgs] | None = None,
        source_result_ids: list[str] | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        try:
            normalized_columns, normalized_rows = _normalize_direct_table(
                rows=rows,
                columns=columns or [],
            )
        except ValueError as exc:
            return context.result(
                "build_table_artifact_from_rows",
                {"error": str(exc), "row_count": len(rows or [])},
                summary=f"Direct table artifact rejected: {exc}",
                status="error",
                error=str(exc),
            )

        metadata = {
            "row_count": len(normalized_rows),
            "direct_rows": True,
            "source_result_ids": list(source_result_ids or []),
        }
        if notes:
            metadata["notes"] = truncate_text(notes, 1000)

        artifact = _artifact(
            "table",
            title or "Agent table",
            {"columns": normalized_columns, "rows": normalized_rows},
            metadata,
        )
        return context.result(
            "build_table_artifact_from_rows",
            {"artifact_id": artifact["id"], "row_count": len(normalized_rows)},
            summary=f"Built table artifact from {len(normalized_rows)} provided row(s).",
            artifact=artifact,
        )

    def build_chart_artifact(
        title: str,
        chart_type: ChartType,
        rows: list[dict[str, Any]],
        x_key: str | None = None,
        y_keys: list[str] | None = None,
        category_key: str | None = None,
        value_key: str | None = None,
        series: list[ChartSeriesArgs] | None = None,
        x_label: str | None = None,
        y_label: str | None = None,
        notes: str | None = None,
        source_result_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        try:
            normalized = _normalize_chart_artifact(
                chart_type=chart_type,
                rows=rows,
                x_key=x_key,
                y_keys=y_keys,
                category_key=category_key,
                value_key=value_key,
                series=series,
            )
        except ValueError as exc:
            return context.result(
                "build_chart_artifact",
                {"error": str(exc), "row_count": len(rows or [])},
                summary=f"Chart artifact rejected: {exc}",
                status="error",
                error=str(exc),
            )

        row_count = len(normalized["rows"])
        artifact = _artifact(
            "chart",
            title,
            {
                "chart_type": chart_type,
                "rows": normalized["rows"],
                "columns": normalized["columns"],
                "x_key": normalized["x_key"],
                "y_keys": normalized["y_keys"],
                "category_key": normalized["category_key"],
                "value_key": normalized["value_key"],
                "series": normalized["series"],
                "x_label": truncate_text(x_label, 120) if x_label else "",
                "y_label": truncate_text(y_label, 120) if y_label else "",
                "notes": truncate_text(notes, 1000) if notes else "",
            },
            {
                "row_count": row_count,
                "chart_type": chart_type,
                "source_result_ids": list(source_result_ids or []),
                "direct_rows": True,
            },
        )
        return context.result(
            "build_chart_artifact",
            {
                "artifact_id": artifact["id"],
                "chart_type": chart_type,
                "row_count": row_count,
                "series_count": len(normalized["series"]),
            },
            summary=f"Built {chart_type.replace('_', ' ')} chart artifact with {row_count} row(s).",
            artifact=artifact,
        )

    def build_report_artifact(
        title: str,
        purpose: str,
        report_scope: str,
        included_items: list[str],
        sections: list[ReportSectionArgs],
        audience: str | None = None,
        source_result_ids: list[str] | None = None,
        open_questions: list[str] | None = None,
        revision_note: str | None = None,
    ) -> dict[str, Any]:
        normalized_sections, embedded_artifacts = _normalize_report_sections(context, sections)
        clean_included = [str(item) for item in included_items if str(item).strip()]
        if not clean_included:
            return context.result(
                "build_report_artifact",
                {"error": "Report must include at least one clearly specified included item."},
                summary="Report artifact rejected: included_items is required.",
                status="error",
                error="Report must include at least one clearly specified included item.",
            )

        artifact = _artifact(
            "report",
            title,
            {
                "title": truncate_text(title, 160),
                "purpose": truncate_text(purpose, 1000),
                "audience": truncate_text(audience, 300) if audience else "",
                "scope": truncate_text(report_scope, 1500),
                "included_items": clean_included,
                "sections": normalized_sections,
                "embedded_artifacts": embedded_artifacts,
                "open_questions": [str(item) for item in (open_questions or []) if str(item).strip()],
            },
            {
                "section_count": len(normalized_sections),
                "embedded_artifact_count": len(embedded_artifacts),
                "source_result_ids": list(source_result_ids or []),
                "revision_note": truncate_text(revision_note, 1000) if revision_note else "",
                "status": "draft",
            },
        )
        return context.result(
            "build_report_artifact",
            {
                "artifact_id": artifact["id"],
                "section_count": len(normalized_sections),
                "embedded_artifact_count": len(embedded_artifacts),
            },
            summary=(
                f"Built report artifact with {len(normalized_sections)} section(s) "
                f"and {len(embedded_artifacts)} embedded artifact(s)."
            ),
            artifact=artifact,
        )

    def build_map_artifact(
        title: str | None = None,
        entity_keys: list[str] | None = None,
        entity_types: list[str] | None = None,
        limit: int = 100,
        include_phone_points: bool = False,
        phone_start: str | None = None,
        phone_end: str | None = None,
        phones: list[str] | None = None,
    ) -> dict[str, Any]:
        locations = geo_service.get_entities_with_locations(
            entity_types=entity_types,
            case_id=context.case_id,
            entity_keys=(
                sorted(context.allowed_entity_keys)
                if context.allowed_entity_keys is not None
                else None
            ),
        )
        keys = set(entity_keys or [])
        if keys:
            locations = [location for location in locations if location.get("key") in keys]
        total = len(locations)
        locations = locations[:limit]
        # XF-12: a map in a case with phones either holds phone points or says they are left out.
        phone_points: list[dict[str, Any]] = []
        phone_sentence = None
        if not context.significant_scope:
            t = phone_totals()
            if include_phone_points and t.get("location_points"):
                from services.agent import phone_tools
                try:
                    with (context.ledger_session_factory or _financial_session)() as db:
                        got = phone_tools.places(db.connection(), uuid.UUID(context.case_id), start=phone_start,
                                                 end=phone_end, phones=phones or (), limit=phone_tools.MAX_LIMIT)
                except Exception:  # the map keeps its places and says the phone points are left out, and why
                    logger.exception("Agent map phone points failed for case %s", context.case_id)
                    got = {"available": False, "reason": "Phone location points are not in this map: the phones "
                                                         "could not be read just now."}
                if got.get("available") is False:
                    phone_sentence = str(got.get("reason"))
                else:
                    for item in got["items"]:
                        phone_points.append({
                            "key": item["rec"], "rec": item["rec"], "latitude": item["lat"], "longitude": item["lon"],
                            "name": f"Phone {item.get('phone') or ''} point, {item.get('instant') or 'no time'}".replace("  ", " "),
                            "type": "PhoneLocationPoint", "accuracy_m": item.get("accuracy_m"),
                            "unconfirmed": item.get("unconfirmed"), "point_kind": "recorded",
                            "point_kind_words": "Recorded in the evidence"})
                    phone_sentence = (f"Includes {len(phone_points)} of {got['total_matching']:,} phone location "
                                      "points in this window" + (
                                          "; the others are left out of this map." if got.get("has_more") else ".")
                                      + " A point is where a phone recorded itself, not proof a person was there.")
            elif t.get("unreadable"):
                phone_sentence = "The phones could not be counted just now; phone location points are not on this map."
            elif t.get("location_points"):
                phone_sentence = (f"Phone location points are left out of this map; {t['location_points']:,} "
                                  f"{'is' if t['location_points'] == 1 else 'are'} on the phones.")
        from services import map_point_kind
        by_kind = map_point_kind.counts(locations)
        by_kind[map_point_kind.RECORDED] += len(phone_points)
        kind_note = map_point_kind.graph_kind_note(map_point_kind.counts(locations)) if locations else None
        metadata = {"location_count": len(locations), "total_locations": total,
                    "phone_points_included": bool(phone_points), "phone_point_count": len(phone_points),
                    "by_point_kind": by_kind}
        if phone_sentence or kind_note:
            metadata["notes"] = " ".join(x for x in (kind_note, phone_sentence) if x)
        artifact = _artifact(
            "map",
            title or "Agent map",
            {"locations": locations + phone_points},
            metadata,
        )
        return context.result(
            "build_map_artifact",
            {"artifact_id": artifact["id"], "location_count": len(locations), "total_locations": total,
             "phone_points_included": bool(phone_points), "phone_point_count": len(phone_points),
             "by_point_kind": by_kind,
             **({"phone_note": phone_sentence} if phone_sentence else {})},
            summary=(f"Built map artifact with {len(locations)} of {total} location(s)"
                     + (f"; the map shows the first {len(locations)} (limit {limit})." if total > len(locations) else ".")
                     + (f" {kind_note}" if kind_note else "")
                     + (f" {phone_sentence}" if phone_sentence else "")),
            artifact=artifact,
        )

    def wrap(func, *, name: str, description: str, args_schema: type[BaseModel]):
        def guarded(**kwargs):
            try:
                return func(**kwargs)
            except UnsafeCypherError as exc:
                from services.agent.tool_errors import cypher_fix
                text = cypher_fix(str(exc))
                return context.result(
                    name,
                    {"error": text},
                    summary=f"{name} rejected an unsafe Cypher query.",
                    status="error",
                    error=text,
                )

        return StructuredTool.from_function(
            func=guarded,
            name=name,
            description=description,
            args_schema=args_schema,
        )

    return [
        StructuredTool.from_function(
            func=request_clarification,
            name="request_clarification",
            description=(
                "Pause and ask the user a clarification question with 2-4 answer options when a request is ambiguous. "
                "Use before building an artifact if two plausible interpretations would produce meaningfully different outputs."
            ),
            args_schema=ClarificationArgs,
        ),
        StructuredTool.from_function(
            func=get_case_overview,
            name="get_case_overview",
            description="Get case-level graph counts, available entity types, relationship types, and sample entities.",
            args_schema=EmptyArgs,
        ),
        wrap(
            search_graph_entities,
            name="search_graph_entities",
            description=("Find graph entities (people, companies, places, accounts) by name, alias, the names phones "
                         "save for the same person (Dee), initials (D.O.), a surname for a family (Ruiz family), key "
                         "or meaning, best first, with the connections found. A page holds 25; read next_offset "
                         "before concluding someone is absent. exact=true: the words as typed."
                         + (" Several names in one call with queries (each answered apart); use that instead of one "
                            "call per name." if _fit_on("M") else "")),
            args_schema=SearchGraphEntitiesManyArgs if _fit_on("M") else SearchGraphEntitiesArgs,
        ),
        wrap(
            inspect_graph_schema,
            name="inspect_graph_schema",
            description=(
                "Inspect the actual case-scoped Neo4j labels, relationship types, available properties, "
                "property presence counts, and sample values. Use before writing custom Cypher for a label "
                "or property shape you have not already inspected in this run."
            ),
            args_schema=InspectGraphSchemaArgs,
        ),
        wrap(
            get_entity_details,
            name="get_entity_details",
            description=("Load detailed information and immediate connections for one exact graph entity key"
                         + (", or for several with entity_keys." if _fit_on("G") else ".")),
            args_schema=EntityKeysArgs if _fit_on("G") else EntityKeyArgs,
        ),
        wrap(
            get_entity_neighborhood,
            name="get_entity_neighborhood",
            description=("Load a graph neighborhood around one exact entity key."
                         + (" An entity's connections: who and what it links to, by relationship type. Several "
                            "entities at once with entity_keys; only some relationship types with "
                            "relationship_types. Use this, not Cypher, for connections." if _fit_on("G") else "")),
            args_schema=EntityNeighborhoodManyArgs if _fit_on("G") else EntityNeighborhoodArgs,
        ),
        wrap(
            find_paths_between_entities,
            name="find_paths_between_entities",
            description="Find shortest case-scoped relationship paths between two exact entity keys.",
            args_schema=PathArgs,
        ),
        wrap(
            search_documents,
            name="search_documents",
            description=("Search the current case's documents by meaning and by their words "
                         "(other forms of a word included), best first, 25 a page: the best whole, the rest as "
                         "excerpts around the match. total_matching counts every passage found; read next_offset "
                         "before concluding a document is silent. 'search' says whether meaning search ran. "
                         "include_below_floor or exact=true: the older passage search with its relevance floor."),
            args_schema=SearchDocumentsArgs,
        ),
        wrap(
            search_exact_words,
            name="search_exact_words",
            description=("Find exact words across every document's stored text: a name, an account number, a phrase. "
                         "Use it when the words themselves matter; use search_documents for meaning. Each hit has its "
                         "cite (doc://file/page: copy it), its page and read_by (what read that text; say so when it "
                         "was OCR or a model). A hit is a literal match, not proof of meaning. Totals are the whole "
                         "case; paged by document: pass next_offset for more."),
            args_schema=SearchExactWordsArgs,
        ),
        wrap(
            run_cypher,
            name="run_readonly_cypher",
            description=_cypher_description(),
            args_schema=ReadonlyCypherArgs,
        ),
        wrap(
            get_timeline_events,
            name="get_timeline_events",
            description=("Retrieve chronological events from the current case, filtered by type, date window, people (names, "
                "aliases or keys) and words in the event's text: graph events (source 'graph event', "
                "paged by next_cursor, with total) and the investigator's own Timeline additions (ledger payments, "
                "money trails, findings, phone records; source 'investigator addition: ...', paged by "
                "additions.next_offset, with total)."),
            args_schema=TimelineArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("get_money_between", "get_money_between", **kw),
            name="get_money_between",
            description=("How much money moved between two parties, A to B and B to A: the one function the Graph "
                "pair edge also uses. p0 to p2 summed per currency, p3 stated beside and never added in, phone "
                "readings of money counted never summed; parties by reviewed identity (party:<id>, account:<id>, "
                "entity:<key>), never by printed name. Says how many open judgement calls the figure rests on. "
                "Use this, never summed graph TRANSFERRED_TO amounts, for any total between two parties."),
            args_schema=MoneyBetweenArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("get_leads", "get_leads", **kw),
            name="get_leads",
            description=("The Review step's leads for a matter of trusted money (whose money it was, who was trusted "
                "with it): each lead's check, reason, limitation, total (p0 to p2, p3 beside), status (open, "
                "explained, unexplained, needs a record), the decisions a person recorded with who and why, Loupe's "
                "proposals (never applied), its place against the investigator's brief, and its payments as "
                "txn://<id>. Read only. A lead is a reason to look, never a finding."),
            args_schema=LeadsArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("get_trades", "get_trades", **kw),
            name="get_trades",
            description=("Trades and holdings read from the case's brokerage statements: instrument as printed "
                "(issuer and series; ISIN only when printed), quantity, price, trade date (the printed operation "
                "day) and settlement date, commission, premium, tax and net, each cited to the printed line with "
                "its cash leg in the money ledger. Totals per instrument are computed here. No time of execution "
                "is printed: set a trade against calls and messages by date, never by a time it does not carry. "
                "origin.kind 'model' means a model read it and no person has confirmed it; say so."),
            args_schema=TradesArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("get_judgement_calls", "get_judgement_calls", **kw),
            name="get_judgement_calls",
            description=("The case's judgement calls (machine judgements a person confirms or corrects), filtered by "
                "subject, status (open, confirmed, corrected) and rule; each with its sentence, file and page, who "
                "made it and how it was resolved. An open call means no person has confirmed it."),
            args_schema=JudgementCallsArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("get_decisions", "get_decisions", **kw),
            name="get_decisions",
            description=("The recorded decisions on one payment, statement, period or account, oldest first: what "
                "changed, the reason, who decided and, when a model drafted it, the model (made_by.kind = model). "
                "Without a subject: every decision of the case, newest first, with counts by decision, by who decided "
                "and how many a model drafted."),
            args_schema=DecisionsArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("get_statement_continuity", "get_statement_continuity", **kw),
            name="get_statement_continuity",
            description=("One account's statement run: each period with its opening and closing, the seams between "
                "them, and the coverage it supports (covered from and to, gaps with no statement, breaks where "
                "balances do not meet, overlaps, periods whose arithmetic did not close). Use before saying a "
                "payment is absent."),
            args_schema=StatementContinuityArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("get_account_mentions", "get_account_mentions", **kw),
            name="get_account_mentions",
            description=("Account numbers printed in payment descriptions and counterparties, each with how many "
                "payments mention it and whether a statement for a matching account is in the case "
                "(show=missing: only those with none)."),
            args_schema=AccountMentionsArgs,
        ),
        wrap(
            lambda **kw: read_ledger_extra("find_connected_payments", "find_connected_payments", **kw),
            name="find_connected_payments",
            description=("For one payment (id or reference): mode=connected lists every possible other side of it "
                "in this case (money the other way in another account: same or near amount, fees, splits, another "
                "currency, shared references, account numbers, names), mode=onward lists the payments out of the "
                "account the money arrived in shortly after (the next step of the trail), mode=search searches the "
                "whole case (amounts 825.62, 800-900, 825±10; dates 2024-01-02..2024-01-09; names, references) "
                "graded against it. Each candidate has a rule-computed strength and its reasons. Never links: say "
                "that a person links a candidate."),
            args_schema=ConnectedPaymentsArgs,
        ),
        wrap(
            get_financial_transactions,
            name="get_financial_transactions",
            description=("Read saved imported payments directly from the current case ledger, with corrected values, source references, "
                "complete-scope totals and explicit pagination. search finds rows by meaning and by the forms statements "
                "print (CHK, DEP, BR, PMT, TFR), best first, with no totals; exact=true filters the words as written, with totals. "
                "Use next_offset and revision for every subsequent page. "
                "A page is not the full dataset. records=excluded or incomplete inspects records outside totals. "
                "Intelligence mode is a separate contextual graph reader and cannot establish complete imported coverage."),
            args_schema=FinancialArgsMany if _fit_on("M") else FinancialArgs,
        ),
        wrap(
            analyze_financial_transactions,
            name="analyze_financial_transactions",
            description=("Calculate exact totals across ALL matching imported payments, grouped by account, month, counterparty or category. "
                "Groups are paged; calculations are not limited to the returned page. Currencies and account types stay separate. "
                "Start here for a full financial analysis, use get_financial_coverage for known sources/accounts, and inspect payments for evidence. "
                "Net postings are not an account balance; internal transfers are not automatically eliminated. "
                "Its search keeps only rows holding every word as written, and statements abbreviate (CHK, DEP, BR): "
                "find the rows with get_financial_transactions first, then sum them here by the words they print."),
            args_schema=FinancialAnalysisArgsMany if _fit_on("M") else FinancialAnalysisArgs,
        ),
        wrap(
            get_financial_coverage,
            name="get_financial_coverage",
            description=("Read the current case's registered financial accounts and statement periods, including source-backed accounts with no payments, "
                "plus payment, source, period and excluded/incomplete-record counts. Page through items with next_offset and revision. "
                "Coverage describes recorded evidence; it does not prove every statement or payment has been supplied or extracted."),
            args_schema=FinancialPageArgs,
        ),
        wrap(
            lambda **kw: read_phones("phone_find_people", "find_people", **kw),
            name="phone_find_people",
            description=("Find people on this case's phones by name, number, email or app id: each identity with "
                "every phone's name for it and how many messages and calls it has. Says 'Not in this case' when "
                "nothing on this case's phones matches."),
            args_schema=PhoneFindPeopleArgs,
        ),
        wrap(
            lambda **kw: read_phones("phone_messages", "messages", **kw),
            name="phone_messages",
            description=("Read messages and calls on this case's phones in full, as the Conversations screen lists "
                "them. mode is between (only among these people) or any (involving any of them); there is no other "
                "mode. For activity around a date set start and end; phones and search narrow it further. States "
                "total_matching, has_more and next_offset; every row has a rec:// link to cite and says when it rests on a reading not yet confirmed. Cite every claim "
                "with its rec:// link and state the coverage sentence."),
            args_schema=PhoneMessagesArgs,
        ),
        wrap(
            lambda **kw: read_phones("phone_contact_summary", "contact_summary", **kw),
            name="phone_contact_summary",
            description=("One person's messages and calls across every phone in this case: totals by kind and the "
                "first and last contact, each with its rec:// link."),
            args_schema=PhonePersonArgs,
        ),
        wrap(
            lambda **kw: read_phones("phone_coverage", "coverage", **kw),
            name="phone_coverage",
            description=("The phones in this case: owner, the period each covers, what each holds, deleted messages "
                "and calls, and any phone not fully read. Use it to say what the phones can and cannot show."),
            args_schema=EmptyArgs,
        ),
        wrap(
            lambda **kw: read_phones("phone_places", "places", **kw),
            name="phone_places",
            description=("Location points recorded on this case's phones in a window, with accuracy as reported and "
                "rec:// links. Points are where a phone recorded itself, not proof a person was there."),
            args_schema=PhonePlacesArgs,
        ),
        wrap(
            lambda **kw: read_phones("phone_money_readings", "money_readings", **kw),
            name="phone_money_readings",
            description=("Money the phones record (bank alerts, bank texts and emails) from the last run of Money on "
                "the phones, each with how it compares with the ledger and the payment it links to. A reading from "
                "a phone is never a statement."),
            args_schema=PhoneMoneyArgs,
        ),
        wrap(
            lambda **kw: read_phones("phone_colocation_results", "colocation_results", **kw),
            name="phone_colocation_results",
            description="Together-and-apart runs already made in this case, with their subjects, windows and pairs.",
            args_schema=PhonePageArgs,
        ),
        wrap(
            lambda record: read_phones("phone_record", "record", record_uid=record),
            name="phone_record",
            description="One phone record in full, every field, by its record id or rec:// link.",
            args_schema=PhoneRecordArgs,
        ),
        # agent-phones: phones read as the screens read them, and joined to money (phone_cross_tools.TOOLS)
        *[wrap(functools.partial(read_phones, name, func, "phone_cross_tools"), name=name, description=desc,
               args_schema=args) for name, func, args, desc in _phone_cross_tools()],
        wrap(
            get_map_locations,
            name="get_map_locations",
            description=("Retrieve geocoded case entities for map reasoning. States total, returned and next_offset; "
                "read further pages with offset. places_by_country counts every mapped place; to count or list the "
                "places in one country or town, pass place (e.g. 'Spain') and read total. These places were looked "
                "up by Loupe from written words in the evidence (point_kind looked_up), unless a person placed them "
                "(placed_by_person): never call one a recorded position or say someone was there because of it."),
            args_schema=MapArgs,
        ),
        wrap(
            lambda **kw: read_question("check_statements", "check_statements", **kw),
            name="check_statements",
            description=("For: testing statements against the records in one call: a claim, each side's version "
                "(the State's and the defence's), each line of a witness's account, a proffer, or the other side of "
                "your own answer. Each statement is searched on the ledger, the phones, the documents and the graph "
                "by its people, terms and document questions (and period), and comes back with candidate records, "
                "each cited, and what was searched or out of reach. You then say which records support and which "
                "contradict each statement, as your reading. Not for: one lookup of one name or number (use "
                "search_case), reading a known record, or building a table or report."),
            args_schema=CheckStatementsArgs,
        ),
        wrap(deep_checklist, name="deep_checklist",
             description=("Deep investigation only: the coverage checklist with true counts of items closed and units "
                          "covered. Free: not a tool step."), args_schema=EmptyArgs),
        wrap(deep_mark, name="deep_mark",
             description=("Deep investigation only: mark checklist items done (with the units covered, such as every "
                          "phone), not_done (with the reason) or in_progress. Free: not a tool step."),
             args_schema=DeepMarksArgs),
        wrap(deep_notebook_add, name="deep_notebook_add",
             description=("Deep investigation only: keep findings in the run notebook, each with its citation link. "
                          "The notebook is outside your context and is given in full to the report writer. Cite the "
                          "very record or page the fact came from (its own link); one link may support only what "
                          "that record shows. Free: not a tool step."), args_schema=DeepNotesArgs),
        wrap(deep_notebook_read, name="deep_notebook_read",
             description=("Deep investigation only: read back the notebook's notes, all or one item's, in pages. Free."),
             args_schema=DeepNotebookReadArgs),
        wrap(
            record_working_notes,
            name="record_working_notes",
            description=("Keep the facts you have established, each with the citation it rests on (the rec://, "
                "txn:// or doc:// link from the result, or a page link) and the result_id it came from. Notes stay in "
                "full for the rest of the run, while earlier results become digests, so note what the answer needs "
                "instead of reading a result again. It does not count as a tool step; call it in the same turn as "
                "your next tools. Not for questions to yourself or plans."),
            args_schema=WorkingNotesArgs,
        ),
        wrap(
            read_tool_result_page,
            name="read_tool_result_page",
            description=("Read the part of an earlier tool result that was not shown. When a tool message has a "
                "_paging note with next_page, call this with its result_id, path and offset. For a digest of an "
                "earlier result (digest_of), call it with the result_id alone to read the whole result again. Do not "
                "repeat the original tool call to see more."),
            args_schema=ResultPageArgs,
        ),
        wrap(
            build_graph_artifact,
            name="build_graph_artifact",
            description=(
                "Create a focused graph artifact from the nodes and relationships you have selected. Prefer the "
                "default selected_subgraph mode with node_keys, source_result_ids from prior tool results, or a "
                "safe graph query returning node keys/source_key/target_key/relationship_type. Use specialized "
                "modes only as fallback shortcuts. Use filters and size caps to match the user's requested scope exactly."
            ),
            args_schema=GraphArtifactArgs,
        ),
        wrap(
            build_table_artifact,
            name="build_table_artifact",
            description=(
                "Create a mini table artifact from a safe read-only Cypher query. Use this for database-backed "
                "tables where rows should come directly from Neo4j."
            ),
            args_schema=TableArtifactArgs,
        ),
        wrap(
            build_table_artifact_from_rows,
            name="build_table_artifact_from_rows",
            description=(
                "Create a table artifact directly from rows you have synthesized from prior tool evidence. "
                "Use for analytical tables such as ranked contradictions, witness matrices, issue lists, "
                "or other findings that are not a single database query. Values must be scalar."
            ),
            args_schema=DirectTableArtifactArgs,
        ),
        wrap(
            build_chart_artifact,
            name="build_chart_artifact",
            description=(
                "Create a chart artifact directly from rows you have synthesized from prior tool evidence. "
                "Supports bar, stacked_bar, line, area, pie, donut, and scatter charts. Use for comparisons, "
                "distributions, trends over time, transaction volumes, severity counts, and other numeric summaries."
            ),
            args_schema=ChartArtifactArgs,
        ),
        wrap(
            build_report_artifact,
            name="build_report_artifact",
            description=(
                "Create a report artifact from clearly agreed report scope, purpose, included items, and sections. "
                "Use only after the user has specified what should be included or after you have asked clarifying "
                "questions until the report scope is clear. Sections may embed graph, table, or chart artifacts by artifact_id."
            ),
            args_schema=ReportArtifactArgs,
        ),
        wrap(
            build_map_artifact,
            name="build_map_artifact",
            description=("Create a mini map artifact for display in the Agent workspace. In a case with phones, set "
                "include_phone_points to put the phones' recorded points on it; otherwise the map says they are "
                "left out."),
            args_schema=MapArtifactArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_casework("get_casework", "casework", **kw),
            name="get_casework",
            description=("Read this case's notes, findings and theories, newest first, each with its links. Phone "
                "links come back with their citation: a message or call as its rec:// link with the record in full, "
                "a conversation, selection, phone or analysis with what it holds. Cite those links in the answer. A link "
                "with link_state collected something that was corrected or read differently since: say so when "
                "citing it."),
            args_schema=CaseworkArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_casework("get_dossier", "dossier", **kw),
            name="get_dossier",
            description=("Read one dossier of this case (by id or name): summary, contacts, links, assessments with "
                "how each was made, and interview evidence, every link with its citation (rec:// for phone records, "
                "doc:// for files). A link with link_state collected something that was corrected or read differently "
                "since: say so when citing it. Says 'Not in this case' when no dossier in this case matches."),
            args_schema=DossierArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_case_material("list_dossiers", "list_dossiers", **kw),
            name="list_dossiers",
            description=("List this case's dossiers (people and organisations), each with how many links, "
                "assessments and interviews it holds and its page link (href). Read one with get_dossier."),
            args_schema=ListDossiersArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_case_material("get_evidence_files", "evidence_files", **kw),
            name="get_evidence_files",
            description=("The case's evidence files and their processing state: counts of files processed, waiting, "
                "being processed and failed (as the Evidence page lists them, and how many more phone conversation "
                "documents there are), then a page of files, failed first, each with its failure in words and its "
                "doc:// link. Filter by state or part of the name. Use this for any question about which files are in "
                "the case or whether a file was processed; search_documents reads their text."),
            args_schema=EvidenceFilesArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_case_material("get_interviews", "interviews", **kw),
            name="get_interviews",
            description=("Interviews recorded on the case's dossiers (who took part, when, state, notes and the "
                "files attached, each with its doc:// link and dossier page link), and the recordings of the case "
                "that have a transcript, with whether a person reviewed it. Read a transcript with get_transcript."),
            args_schema=InterviewsArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_case_material("get_transcript", "transcript", **kw),
            name="get_transcript",
            description=("One recording's transcript text, paged by characters, with whether it is the machine "
                "transcript or reviewed or published by a person. Cite it by its doc:// link."),
            args_schema=TranscriptArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_case_material("get_theory", "theory", **kw),
            name="get_theory",
            description=("One theory read whole (by id or title words): its statement, every addition oldest first "
                "(records, selections, quotes, agent answers) with who added it and why, its relationship (supports, "
                "contradicts, context), up to 25 members of each with their facts, and every narrative, a model's "
                "labelled as a model reading with whether a person confirmed it. List theories with get_casework "
                "kinds [theory]. Cite the theory by its href."),
            args_schema=TheoryArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_case_material("get_significant_layer", "significant_layer", **kw),
            name="get_significant_layer",
            description=("What is in this case's Significant layer: every item with its name and kind from the graph, "
                "how it was added (by a person, from a merge, from the agent), by whom and when, with counts by kind. "
                "Use this for 'what is significant' or 'is X in the Significant layer'."),
            args_schema=SignificantLayerArgs,
        ),
        StructuredTool.from_function(
            func=lambda **kw: read_case_material("get_reports", "reports", **kw),
            name="get_reports",
            description=("The case's saved financial reports (newest first, each with its text and page link) and "
                "what the casework report would hold, section by section, if it were exported now."),
            args_schema=ReportsArgs,
        ),
    ] + _proposal_tools(context) + _cross_case_tools(context) + _match_tools(context) + _deliverable_tools(context) + _source_read_tools(context) + _bulk_reading_tools(context) + _conversation_read_tools(context) + _workspace_read_tools(context) + _relation_tools(context)


def _deliverable_tools(context):
    from services.agent.deliverable_tools import make_deliverable_tools
    return make_deliverable_tools(context)


def _source_read_tools(context):
    from services.agent.source_read_tools import make_source_read_tools
    return make_source_read_tools(context)


def _bulk_reading_tools(context):
    from services.agent.bulk_reading import make_bulk_reading_tools
    return make_bulk_reading_tools(context)


def _conversation_read_tools(context):
    from services.agent.conversation_read_tools import make_conversation_read_tools
    return make_conversation_read_tools(context)


def _relation_tools(context):
    from services.agent.relation_tools import make_relation_tools
    return make_relation_tools(context)


def _workspace_read_tools(context):
    from services.agent.workspace_read_tools import make_workspace_read_tools
    return make_workspace_read_tools(context)


def _statements_outside_ledger(db, case_id):
    """financial_ledger_tools.statements_outside_ledger, or a plain 'unavailable' when the queue cannot be read (the
    summary then does not call the totals complete)."""
    from services.agent.financial_ledger_tools import statements_outside_ledger
    try:
        return statements_outside_ledger(db, case_id=case_id)
    except Exception:
        logger.exception("Agent ledger: statements outside the ledger could not be read for case %s", case_id)
        return {"unavailable": True}


def ledger_population_words(data):
    """What the ledger read's totals cover: complete only when no statement of the case waits outside the ledger."""
    outside = (data.get("coverage") or {}).get("statements_outside_ledger") or {}
    if not outside or outside.get("unavailable"):
        return ("totals cover the imported statements; whether any statement still waits outside the ledger could "
                "not be checked.")
    if outside.get("statements_not_in_ledger"):
        return "totals cover the imported statements only. " + outside["sentence"]
    return "totals cover the complete matching payment population, separated by currency and account type."
