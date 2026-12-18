"""Graph follow-up: draw the committed ledger into Neo4j, after the ledger is done.

:mod:`services.financial.projection` builds the Cypher that makes a case's graph
match its ledger, and deliberately runs none of it.  This module is the caller
it was waiting for.  Three rules shape it.

*After the commit, never inside it.*  Admission commits the ledger first and
only then asks for a follow-up.  Nothing here can roll back, fail or delay a
ledger write: a projection that fails leaves the ledger exactly as committed
and the failure is recorded as a graph follow-up status, retried with backoff.
Ledger completion and graph follow-up are validated separately.

*One code path.*  The import worker, the drift check and the backfill command
all call :func:`project_case_graph`.  It reads the whole case from the ledger
(the projection is whole-case: retraction is by digest, so a partial input
would retract everything it did not mention) and applies the plan in one Neo4j
transaction.  Re-running it is idempotent: every write is a ``MERGE`` on a
content-derived key, and an unchanged ledger produces the same digest.

*Bounded.*  Retries back off exponentially to a cap and never spin.  A running
projection checks a stop flag between statements, so shutdown waits for at most
one statement, and the open Neo4j transaction is rolled back rather than left
half-applied.

Durable state lives on a ``FinancialLedgerProjection`` marker node per case,
written in the same transaction as the projection, so the marker can never
claim a projection the graph does not hold.  It records the digest and the
ledger fingerprint it was built from.  Failures are recorded on it best-effort
(the graph may be the thing that is down) and also held in process memory, so a
status read can always say why a case is behind.

Which cases are followed up automatically: those an import asked for, and those already carrying a marker whose ledger fingerprint has
since drifted.  A case that has never been projected is not picked up by the
drift check; it is projected by its next import or by the backfill command
(``python -m scripts.financial_graph_backfill``), which is the same code path.

Where they run: with a lock directory, once per host in the batch-rounds child
(:mod:`services.financial.batch_rounds`); a web worker hands its requests over as
files (:func:`hand_off_to`).  Without one, in the worker that asked.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Optional
from uuid import UUID

from neo4j import Query
from sqlalchemy import func, select

from postgres.models.case import Case
from postgres.models.evidence import EvidenceFile
from postgres.models.financial import (
    FinancialAccount,
    FinancialSourceDocument,
    FinancialStatementPeriod,
    FinancialTransaction,
)
from services.financial import projection

log = logging.getLogger(__name__)

MARKER_LABEL = "FinancialLedgerProjection"
ENABLED_ENV = "LOUPE_FINANCIAL_GRAPH_FOLLOWUP"

GRAPH_CONNECTION_TIMEOUT = 20
# One transaction carries the whole case.  Generous, because a large case is
# tens of thousands of MERGEs; bounded, because an unbounded graph transaction
# is how a shutdown waits forever.
GRAPH_TRANSACTION_TIMEOUT = 900

# Coalescing.  A batch import admits statements every few seconds; projecting
# the whole case after each one would redraw it hundreds of times.  A request
# waits for a quiet interval, but never longer than the maximum deferral, so a
# long import still shows progress in the graph.
QUIET_SECONDS = 20
MAX_DEFER_SECONDS = 300

RETRY_BASE_SECONDS = 30
RETRY_CAP_SECONDS = 1800
# The ledger moved under a projection; try again soon, without counting it
# against the case as a failure.
STALE_RETRY_SECONDS = 5

DRIFT_SCAN_SECONDS = 300

_CONSTRAINT = Query(
    f"CREATE CONSTRAINT financial_ledger_projection_case IF NOT EXISTS "
    f"FOR (m:{MARKER_LABEL}) REQUIRE m.case_id IS UNIQUE",
    timeout=GRAPH_CONNECTION_TIMEOUT,
)

# Without these every MERGE and edge MATCH on a projected label is a label scan,
# which makes a whole-case projection quadratic in its transaction count.
# Indexes, unlike the uniqueness constraints projection.py recommends, cannot
# fail on existing duplicate keys, so ensuring them here is safe and idempotent.
KEY_INDEXES = tuple(
    f"CREATE INDEX projected_{label.lower()}_case_key IF NOT EXISTS "
    f"FOR (n:{label}) ON (n.case_id, n.key)"
    for label in projection.PROJECTED_LABELS
)
GRAPH_INDEXES = KEY_INDEXES + projection.RECOMMENDED_INDEXES
_indexes_ensured: list[bool] = [False]

# Taking the marker first serialises concurrent projections of one case: every
# writer increments the same property, so the second waits on the first's lock.
_LOCK_MARKER = f"""
MERGE (m:{MARKER_LABEL} {{case_id: $case_id}})
SET m.system_node = true, m.projection_lock = coalesce(m.projection_lock, 0) + 1
RETURN m.digest AS digest, m.ledger_fingerprint AS ledger_fingerprint, m.status AS status
"""

_COMPLETE_MARKER = f"""
MATCH (m:{MARKER_LABEL} {{case_id: $case_id}})
SET m.status = 'current', m.digest = $digest, m.ledger_fingerprint = $fingerprint,
    m.transaction_count = $transaction_count, m.node_count = $node_count,
    m.edge_count = $edge_count, m.refusal_count = $refusal_count,
    m.projection_version = $projection_version, m.completed_at = datetime()
REMOVE m.last_error, m.failed_attempts, m.last_failed_at, m.next_attempt_at
"""

_RECORD_FAILURE = f"""
MERGE (m:{MARKER_LABEL} {{case_id: $case_id}})
SET m.system_node = true, m.status = 'retrying', m.last_error = $error,
    m.failed_attempts = $attempts, m.last_failed_at = datetime(),
    m.next_attempt_at = datetime() + duration({{seconds: $delay}})
"""

_READ_MARKER = f"""
MATCH (m:{MARKER_LABEL} {{case_id: $case_id}})
RETURN m.status AS status, m.digest AS digest, m.ledger_fingerprint AS ledger_fingerprint,
       m.transaction_count AS transaction_count, m.refusal_count AS refusal_count,
       toString(m.completed_at) AS completed_at, m.last_error AS last_error,
       m.failed_attempts AS failed_attempts, toString(m.next_attempt_at) AS next_attempt_at
"""

_ALL_MARKERS = f"""
MATCH (m:{MARKER_LABEL})
WHERE m.case_id IS NOT NULL
RETURN m.case_id AS case_id, m.ledger_fingerprint AS ledger_fingerprint
"""


class GraphFollowUpError(Exception):
    """A projection could not be applied; the ledger is unaffected."""


class ProjectionStale(GraphFollowUpError):
    """The ledger changed between reading it and applying the plan."""


class ProjectionStopped(GraphFollowUpError):
    """Shutdown was requested part-way through; the graph transaction was rolled back."""


class UnexpectedEmptyProjection(GraphFollowUpError):
    """The plan would erase the case's projection although the ledger has admitted rows."""


def follow_up_enabled() -> bool:
    return os.getenv(ENABLED_ENV, "1").strip().lower() not in ("0", "false", "off", "no")


# ---------------------------------------------------------------------------
# Reading the ledger
# ---------------------------------------------------------------------------


_FINGERPRINTED = (FinancialAccount, FinancialSourceDocument, FinancialStatementPeriod, FinancialTransaction)


def ledger_fingerprint(db, case_id) -> str:
    """A cheap change detector for everything the projection reads.

    Row count and latest ``updated_at`` per table, plus row counts by status.  Insertions and deletions
    move the count; updates through the ORM or Core move ``updated_at``.  It is
    a trigger for re-projection, not proof of equality: the digest comparison
    inside :func:`apply_snapshot` is what decides whether anything is written.
    """
    parts = []
    for model in _FINGERPRINTED:
        count, latest = db.execute(
            select(func.count(), func.max(model.updated_at)).where(model.case_id == case_id)
        ).one()
        parts.append([model.__tablename__, int(count or 0), latest.isoformat() if hasattr(latest, 'isoformat') else latest])
    # Status moves (admit, quarantine, supersede) decide what is drawn, and must
    # be seen even when a timestamp does not move: PostgreSQL ``now()`` is the
    # transaction start, and SQLite stamps to the second.
    for model, column in ((FinancialTransaction, FinancialTransaction.ledger_status),
                          (FinancialSourceDocument, FinancialSourceDocument.status)):
        parts.append([model.__tablename__ + ".status", sorted(
            [str(value), int(count)] for value, count in db.execute(
                select(column, func.count()).where(model.case_id == case_id).group_by(column)))])
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class CaseSnapshot:
    case_id: str
    fingerprint: str
    admitted_count: int
    plan: projection.ProjectionPlan


def snapshot_case(db, case_id, *, batch_size: int = projection.DEFAULT_BATCH_SIZE) -> CaseSnapshot:
    """Read the whole case and build its plan.

    The fingerprint is read first.  Under READ COMMITTED a commit can land
    between the fingerprint and the rows; the snapshot then carries an older
    fingerprint than its data, which only ever causes one extra re-projection,
    never a missed one.
    """
    case_id = UUID(str(case_id))
    fingerprint = ledger_fingerprint(db, case_id)
    accounts = [projection.account_from_row(row) for row in db.scalars(
        select(FinancialAccount).where(FinancialAccount.case_id == case_id).order_by(FinancialAccount.id))]
    documents = [
        projection.document_from_row(row, original_filename=filename)
        for row, filename in db.execute(
            select(FinancialSourceDocument, EvidenceFile.original_filename)
            .outerjoin(EvidenceFile, EvidenceFile.id == FinancialSourceDocument.evidence_file_id)
            .where(FinancialSourceDocument.case_id == case_id)
            .order_by(FinancialSourceDocument.id))
    ]
    periods = [projection.period_from_row(row) for row in db.scalars(
        select(FinancialStatementPeriod).where(FinancialStatementPeriod.case_id == case_id)
        .order_by(FinancialStatementPeriod.id))]
    transactions = [projection.transaction_from_row(row) for row in db.scalars(
        select(FinancialTransaction).where(FinancialTransaction.case_id == case_id)
        .order_by(FinancialTransaction.id))]
    # Counted by a separate query, so an adapter or join that silently returned
    # nothing cannot also make the guard below agree with it.
    admitted = int(db.scalar(select(func.count()).select_from(FinancialTransaction).where(
        FinancialTransaction.case_id == case_id, FinancialTransaction.ledger_status == "admitted")) or 0)
    plan = projection.project_case(case_id, accounts=accounts, documents=documents, periods=periods,
                                   transactions=transactions, batch_size=batch_size)
    return CaseSnapshot(case_id=str(case_id), fingerprint=fingerprint, admitted_count=admitted, plan=plan)


_IDENTIFIER = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def summarize(snapshot: CaseSnapshot) -> dict:
    plan = snapshot.plan
    nodes: dict[str, int] = {}
    for node in plan.nodes:
        nodes[node.label] = nodes.get(node.label, 0) + 1
    edges: dict[str, int] = {}
    for edge in plan.edges:
        edges[edge.type] = edges.get(edge.type, 0) + 1
    refusals: dict[str, int] = {}
    for refusal in plan.refusals:
        # Grouped by reason with identifiers removed, so a report on a large
        # case reads as a handful of causes rather than thousands of lines.
        reason = refusal.subject + ": " + _IDENTIFIER.sub("<id>", refusal.reason)
        refusals[reason] = refusals.get(reason, 0) + 1
    return dict(case_id=snapshot.case_id, digest=plan.digest, ledger_fingerprint=snapshot.fingerprint,
                admitted_transactions=snapshot.admitted_count, transaction_count=plan.transaction_count,
                nodes=nodes, edges=edges, statement_count=len(plan.statements),
                refusal_count=len(plan.refusals), refusals_by_reason=refusals)


# ---------------------------------------------------------------------------
# Writing the graph
# ---------------------------------------------------------------------------


def read_marker(graph, case_id) -> Optional[dict]:
    record = graph.run(_READ_MARKER, case_id=str(case_id)).single()
    return dict(record) if record else None


def ensure_graph_indexes(graph) -> None:
    """Idempotent schema setup for the projection; once per process."""
    if _indexes_ensured[0]:
        return
    graph.run(_CONSTRAINT).consume()
    for statement in GRAPH_INDEXES:
        graph.run(Query(statement, timeout=GRAPH_CONNECTION_TIMEOUT)).consume()
    _indexes_ensured[0] = True


def missing_graph_indexes(graph) -> list[str]:
    """Which of :data:`GRAPH_INDEXES` the graph does not have yet (read only)."""
    present = {r["name"] for r in graph.run("SHOW INDEXES YIELD name RETURN name").data()}
    return [s.split(" ")[2] for s in GRAPH_INDEXES if s.split(" ")[2] not in present]


def apply_snapshot(graph, snapshot: CaseSnapshot, *, is_current: Optional[Callable[[], bool]] = None,
                   stop: Optional[threading.Event] = None, force: bool = False) -> dict:
    """Apply one case plan in one transaction, with the marker as its lock."""
    plan = snapshot.plan
    if snapshot.admitted_count > 0 and plan.transaction_count == 0:
        raise UnexpectedEmptyProjection(
            f"The ledger has {snapshot.admitted_count} admitted transactions but the plan draws none; "
            "applying it would erase the case's projection. Nothing was written.")
    ensure_graph_indexes(graph)
    with graph.begin_transaction(timeout=GRAPH_TRANSACTION_TIMEOUT) as tx:
        marker = tx.run(_LOCK_MARKER, case_id=snapshot.case_id).single()
        # Revalidated under the marker lock, so an older snapshot that waited
        # behind a newer writer cannot overwrite it.
        if is_current is not None and not is_current():
            tx.rollback()
            raise ProjectionStale("The ledger changed while the projection was being prepared.")
        unchanged = bool(marker) and marker["digest"] == plan.digest
        if not unchanged or force:
            for statement in plan.statements:
                if stop is not None and stop.is_set():
                    tx.rollback()
                    raise ProjectionStopped("Shutdown requested; the projection was rolled back.")
                tx.run(statement.cypher, dict(statement.parameters)).consume()
        tx.run(_COMPLETE_MARKER, case_id=snapshot.case_id, digest=plan.digest,
               fingerprint=snapshot.fingerprint, transaction_count=plan.transaction_count,
               node_count=len(plan.nodes), edge_count=len(plan.edges), refusal_count=len(plan.refusals),
               projection_version=projection.PROJECTION_VERSION).consume()
        tx.commit()
    return dict(outcome="unchanged" if unchanged and not force else "projected",
                statements_run=0 if unchanged and not force else len(plan.statements))


def record_failure(graph, case_id, *, error: str, attempts: int, delay: float) -> None:
    graph.run(_CONSTRAINT).consume()
    graph.run(_RECORD_FAILURE, case_id=str(case_id), error=error[:500], attempts=attempts,
              delay=int(delay)).consume()


def _default_session_factory():
    from postgres.session import _get_session_local
    return _get_session_local()


def _default_graph_session():
    from services.neo4j_service import neo4j_service
    return neo4j_service.session(connection_acquisition_timeout=GRAPH_CONNECTION_TIMEOUT)


def project_case_graph(case_id, *, session_factory=None, graph_session_factory=None, dry_run: bool = False,
                       force: bool = False, stop: Optional[threading.Event] = None,
                       batch_size: int = projection.DEFAULT_BATCH_SIZE, read_graph: bool = True) -> dict:
    """The one code path: read the case ledger, then (unless ``dry_run``) apply it.

    A dry run never writes.  With ``read_graph`` it also reads the case's marker
    and the reader preflight, so it can say whether a real run would change
    anything and whether existing legacy nodes will hide provenance.
    """
    session_factory = session_factory or _default_session_factory()
    graph_session_factory = graph_session_factory or _default_graph_session
    started = time.monotonic()
    # The SQL snapshot is closed before any graph work starts, so no Postgres
    # transaction or row lock is held while Neo4j is slow or unavailable.
    with session_factory() as db:
        # A case the database does not hold reads as an empty ledger. A case being imported is in that state
        # while its graph is loaded, with the source case's marker copied in: the drift check read it as drifted and
        # retracted every ledger node of the copy, and the import was refused (18 Dec, 35,547 of 58,171 links).
        if not case_exists(db, case_id):
            db.rollback()
            return dict(case_id=str(case_id), skipped="case is not in the database")
        # A case in Deleted items reads as an empty ledger (postgres/soft_delete.py); projecting that would retract
        # its whole ledger graph, analyst edges included. Its graph is left exactly as it is until restore or purge.
        if case_is_deleted(db, case_id):
            db.rollback()
            return dict(case_id=str(case_id), skipped="case is in Deleted items")
        snapshot = snapshot_case(db, case_id, batch_size=batch_size)
        db.rollback()
    report = summarize(snapshot)
    report["read_seconds"] = round(time.monotonic() - started, 3)
    if dry_run:
        report["dry_run"] = True
        if read_graph:
            with graph_session_factory() as graph:
                marker = read_marker(graph, snapshot.case_id)
                preflight = graph.run(projection.PREFLIGHT_CYPHER, case_id=snapshot.case_id).single()
                missing = missing_graph_indexes(graph)
            finding = projection.interpret_preflight(
                preflight["total_amount_nodes"] if preflight else 0,
                preflight["tagged_amount_nodes"] if preflight else 0)
            report["marker"] = marker
            report["would_change_graph"] = not marker or marker.get("digest") != snapshot.plan.digest
            report["missing_graph_indexes"] = missing
            report["legacy_untagged_amount_nodes"] = finding.untagged_amount_nodes
            report["provenance_will_survive_read"] = finding.provenance_will_survive_read
        report["would_refuse_empty_plan"] = snapshot.admitted_count > 0 and snapshot.plan.transaction_count == 0
        return report

    def is_current():
        with session_factory() as db:
            current = ledger_fingerprint(db, UUID(snapshot.case_id))
            db.rollback()
        return current == snapshot.fingerprint

    with graph_session_factory() as graph:
        report.update(apply_snapshot(graph, snapshot, is_current=is_current, stop=stop, force=force))
    report["dry_run"] = False
    report["total_seconds"] = round(time.monotonic() - started, 3)
    return report


# ---------------------------------------------------------------------------
# Scheduling: requests, coalescing, backoff
# ---------------------------------------------------------------------------


@dataclass
class _CaseState:
    first_requested: Optional[float] = None
    last_requested: Optional[float] = None
    request_generation: int = 0
    attempts: int = 0
    next_due: float = 0.0
    last_error: Optional[str] = None
    last_outcome: Optional[str] = None
    running: bool = False
    history: list = field(default_factory=list)


_states: dict[str, _CaseState] = {}
_lock = threading.Lock()
_last_drift_scan: list[float] = [float("-inf")]


def request_follow_up(case_id, *, now: Optional[float] = None, immediate: bool = False) -> None:
    """Ask for this case's graph to be redrawn.  Cheap, never raises.

    Called after the ledger commit.  The work happens later, in
    :func:`run_due`, so a slow or unavailable graph never touches the caller.
    In a web worker whose follow-ups run in the host's batch-rounds child
    (:func:`hand_off_to`), the request is one small file the child takes up;
    otherwise it is recorded in this process.
    """
    try:
        moment = time.monotonic() if now is None else now
        with _lock:
            directory = _handoff_dir[0]
            if directory is None:
                _record_request(str(case_id), moment, immediate)
                serving = _serving_dir[0]
                state = _states[str(case_id)]
                failure = (dict(attempts=state.attempts, last_error=state.last_error) if state.attempts else None)
        if directory is None:
            if serving is not None:
                # A request made in the child itself (its rounds thread): the workers' status sees it at once,
                # not only after the next graph round (a case already retrying keeps its failure).
                _write_pending(serving, case_id, failure)
            return
        _write_hand_off(directory, case_id, immediate)
    except Exception:  # pragma: no cover - a follow-up request must never fail an import
        log.exception("Graph follow-up request for case %s could not be recorded", case_id)


def _record_request(case_id: str, moment: float, immediate: bool) -> None:
    """Under ``_lock``."""
    state = _states.setdefault(case_id, _CaseState())
    if state.first_requested is None:
        state.first_requested = moment - (MAX_DEFER_SECONDS if immediate else 0)
    state.last_requested = moment - (QUIET_SECONDS if immediate else 0)
    state.request_generation += 1


# ---------------------------------------------------------------------------
# Hand-off to the host's batch-rounds child (services/financial/batch_rounds.py)
# ---------------------------------------------------------------------------
#
# With a lock directory the follow-ups run once per host, in the batch-rounds
# child, instead of in every web worker (each worker used to run its own drift
# scan and its own projection of the same case).  Layout under
# ``<lock directory>/graph-follow-up/``:
#
# ``requests/<case>`` and ``requests/<case>.immediate``  written by any process
#     (temporary file in ``tmp/``, then an atomic rename over the request); the
#     file's mtime is when it was asked for.
# ``claimed/<request>.<pid>``  the child renames a request here, records it in
#     process, and only then deletes it.  A request written while it is being
#     claimed lands as a new ``requests/`` file, taken up next round.
# ``pending/<case>``  present while the child holds the case in process (so a
#     worker's status says ``pending``, and a restarted child requests it again).
# ``projected/<case>``  its mtime moves after every projection; the workers'
#     reviewed-identity sweep wakes the case when it sees it move.

HAND_OFF_DIRECTORY = "graph-follow-up"
IMMEDIATE_SUFFIX = ".immediate"
# Set in a web worker whose follow-ups run in the child (requests become files).
_handoff_dir: list = [None]
# Set in the child that runs them (it reads the files and keeps pending/projected).
_serving_dir: list = [None]
_stamps_seen: dict = {}


def hand_off_directory(lock_directory) -> "os.PathLike":
    from pathlib import Path
    return Path(lock_directory) / HAND_OFF_DIRECTORY


def _ensure_layout(directory) -> None:
    for name in ("requests", "tmp", "claimed", "pending", "projected"):
        (directory / name).mkdir(parents=True, exist_ok=True, mode=0o700)


def _case_name(case_id) -> str:
    return str(UUID(str(case_id)))


def _write_hand_off(directory, case_id, immediate: bool) -> None:
    name = _case_name(case_id) + (IMMEDIATE_SUFFIX if immediate else "")
    temporary = directory / "tmp" / f"{name}.{os.getpid()}.{threading.get_ident()}.{time.monotonic_ns()}"
    with open(temporary, "wb"):
        pass
    os.replace(temporary, directory / "requests" / name)


def hand_off_to(directory) -> None:
    """This (web) process no longer runs follow-ups: requests go to ``directory`` for the batch-rounds child.

    Requests already recorded in process (made before the decision) are handed over too."""
    _ensure_layout(directory)
    with _lock:
        _handoff_dir[0] = directory
        waiting = [case for case, state in _states.items() if state.first_requested is not None]
        _states.clear()
    for case in waiting:
        try:
            _write_hand_off(directory, case, False)
        except Exception:
            log.exception("Graph follow-up request for case %s could not be handed to the batch rounds", case)


def handing_off() -> bool:
    return _handoff_dir[0] is not None


def _monotonic_from_wall(wall: float) -> float:
    return time.monotonic() - max(time.time() - wall, 0.0)


def serve_hand_offs(directory) -> None:
    """This process (the batch-rounds child) runs the follow-ups handed to ``directory``.

    Cases a previous child held (``pending/``) or had claimed but not recorded
    (``claimed/``) are requested again, at the time they were first asked for."""
    _ensure_layout(directory)
    _serving_dir[0] = directory
    for left in (directory / "tmp").iterdir():
        # A temporary request older than a minute was left by a killed writer.
        try:
            if time.time() - left.stat().st_mtime > 60:
                left.unlink(missing_ok=True)
        except OSError:
            pass
    leftovers = []
    for path in (directory / "pending").iterdir():
        leftovers.append((path, path.name, False))
    for path in (directory / "claimed").iterdir():
        request = path.name.rsplit(".", 1)[0]
        leftovers.append((path, request.removesuffix(IMMEDIATE_SUFFIX), request.endswith(IMMEDIATE_SUFFIX)))
    for path, case, immediate in leftovers:
        try:
            moment = _monotonic_from_wall(path.stat().st_mtime)
            _case_name(case)
        except (OSError, ValueError):
            continue
        with _lock:
            _record_request(case, moment, immediate)
    _sync_pending()
    for path, _, _ in leftovers:
        if path.parent.name == "claimed":
            path.unlink(missing_ok=True)


def claim_hand_offs() -> int:
    """Turn each request file into an in-process request; returns how many were taken."""
    directory = _serving_dir[0]
    if directory is None:
        return 0
    claimed = []
    for path in sorted((directory / "requests").iterdir(), key=_mtime_or_zero):
        name = path.name
        case = name.removesuffix(IMMEDIATE_SUFFIX)
        try:
            _case_name(case)
        except ValueError:
            log.warning("Graph follow-up request %s is not a case; removed", name)
            path.unlink(missing_ok=True)
            continue
        target = directory / "claimed" / f"{name}.{os.getpid()}"
        try:
            os.rename(path, target)
        except FileNotFoundError:
            continue
        except OSError:
            # One request that cannot be claimed must not stop the projections due this round: it stays in
            # requests/ and is tried again next round.
            log.exception("Graph follow-up request %s could not be claimed; tried again next round", name)
            continue
        try:
            moment = _monotonic_from_wall(target.stat().st_mtime)
        except OSError:
            moment = time.monotonic()  # claimed: recorded now rather than left in claimed/ until a restart
        with _lock:
            _record_request(case, moment, name.endswith(IMMEDIATE_SUFFIX))
        claimed.append(target)
    if claimed:
        # Pending first, so a worker's status never sees neither file.
        _sync_pending()
    for target in claimed:
        target.unlink(missing_ok=True)
    return len(claimed)


def _mtime_or_zero(path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _write_pending(directory, case_id, failure: Optional[dict]) -> None:
    """``pending/<case>``: empty while waiting; after a failed attempt, the failure as JSON (attempts, last_error),
    so a worker's status says ``retrying`` with the reason even when the graph marker could not be written."""
    import json
    path = directory / "pending" / _case_name(case_id)
    body = json.dumps(failure).encode() if failure else b""
    try:
        if path.read_bytes() == body:
            return
    except OSError:
        pass
    temporary = directory / "tmp" / f"pending.{path.name}.{os.getpid()}.{threading.get_ident()}"
    temporary.write_bytes(body)
    os.replace(temporary, path)


def _read_pending(directory, case) -> Optional[dict]:
    """None when there is no pending file; {} while waiting; the failure after a failed attempt."""
    import json
    try:
        body = (directory / "pending" / case).read_bytes()
    except OSError:
        return None
    try:
        failure = json.loads(body) if body else {}
    except ValueError:
        return {}
    return failure if isinstance(failure, dict) else {}


def _sync_pending() -> None:
    """``pending/`` holds exactly the cases this child holds in process (with a failed attempt's reason)."""
    directory = _serving_dir[0]
    if directory is None:
        return
    # Listed before the held cases are read: a request recorded in between is then never removed as not held.
    present = {path.name for path in (directory / "pending").iterdir()}
    with _lock:
        held = {}
        for case, state in _states.items():
            try:
                held[_case_name(case)] = (dict(attempts=state.attempts, last_error=state.last_error)
                                          if state.attempts else None)
            except ValueError:
                pass
    for case, failure in held.items():
        _write_pending(directory, case, failure)
    for case in present - set(held):
        (directory / "pending" / case).unlink(missing_ok=True)


def serve_round(session_factory=None, graph_session_factory=None, *,
                stop: Optional[threading.Event] = None) -> list[dict]:
    """One round in the batch-rounds child: take up handed-off requests, run what is due."""
    claim_hand_offs()
    try:
        return run_due(session_factory, graph_session_factory, stop=stop)
    finally:
        _sync_pending()


def handed_off_request(case_id) -> Optional[dict]:
    """The child's view of this case: None when no request is waiting for or held by the batch-rounds child;
    otherwise {} or, after a failed attempt, {attempts, last_error}."""
    directory = _handoff_dir[0] or _serving_dir[0]
    if directory is None:
        return None
    try:
        case = _case_name(case_id)
    except ValueError:
        return None
    held = _read_pending(directory, case)
    if held is not None:
        return held
    if any(path.exists() for path in (directory / "requests" / case,
                                      directory / "requests" / (case + IMMEDIATE_SUFFIX))):
        return {}
    # Being claimed (renamed into claimed/ and not yet in pending/): still waiting.
    try:
        if any(entry.name.startswith(case) for entry in os.scandir(directory / "claimed")):
            return {}
    except OSError:
        pass
    return None


def projected_since_last_look() -> list[str]:
    """Cases the batch-rounds child projected since this process last looked (none unless handing off)."""
    directory = _handoff_dir[0]
    if directory is None:
        return []
    changed = []
    try:
        entries = list(os.scandir(directory / "projected"))
    except OSError:
        return []
    for entry in entries:
        try:
            stamp = entry.stat().st_mtime_ns
        except OSError:
            continue
        if _stamps_seen.get(entry.name) != stamp:
            _stamps_seen[entry.name] = stamp
            changed.append(entry.name)
    return changed


def _is_due(state: _CaseState, now: float) -> bool:
    if state.running or state.first_requested is None or now < state.next_due:
        return False
    return (now - state.last_requested >= QUIET_SECONDS
            or now - state.first_requested >= MAX_DEFER_SECONDS)


def retry_delay(attempts: int) -> float:
    return float(min(RETRY_BASE_SECONDS * (2 ** max(attempts - 1, 0)), RETRY_CAP_SECONDS))


def case_exists(db, case_id) -> bool:
    return db.execute(select(Case.id).where(Case.id == UUID(str(case_id)))).first() is not None


def case_is_deleted(db, case_id) -> bool:
    from sqlalchemy import text as _text
    return bool(db.execute(_text("SELECT deleted_at IS NOT NULL FROM cases WHERE id = CAST(:c AS uuid)"),
                           {"c": str(case_id)}).scalar())


def _drift_scan(session_factory, graph_session_factory, now: float) -> None:
    with graph_session_factory() as graph:
        markers = graph.run(_ALL_MARKERS).data()
    with session_factory() as db:
        for row in markers:
            case_id = row["case_id"]
            with _lock:
                if _states.get(str(case_id), _CaseState()).first_requested is not None:
                    continue
            try:
                if not case_exists(db, case_id):
                    continue  # not committed yet (an import loading its graph) or removed: nothing to compare
                if case_is_deleted(db, UUID(str(case_id))):
                    continue  # Deleted items: its graph is left as it is
                current = ledger_fingerprint(db, UUID(str(case_id)))
            except ValueError:
                continue
            if current != row.get("ledger_fingerprint"):
                request_follow_up(case_id, now=now, immediate=True)
        db.rollback()


def run_due(session_factory=None, graph_session_factory=None, *, stop: Optional[threading.Event] = None,
            clock: Callable[[], float] = time.monotonic) -> list[dict]:
    """Project every case whose follow-up is due.  Never raises for one case."""
    if not follow_up_enabled():
        return []
    session_factory = session_factory or _default_session_factory()
    graph_session_factory = graph_session_factory or _default_graph_session
    now = clock()
    if now - _last_drift_scan[0] >= DRIFT_SCAN_SECONDS:
        _last_drift_scan[0] = now
        try:
            _drift_scan(session_factory, graph_session_factory, now)
        except Exception as error:
            log.warning("Ledger graph drift check skipped this round: %s", error)
    with _lock:
        due = sorted(case for case, state in _states.items() if _is_due(state, now))
        for case in due:
            _states[case].running = True
    results = []
    for case in due:
        if stop is not None and stop.is_set():
            with _lock:
                _states[case].running = False
            continue
        with _lock:
            generation = _states[case].request_generation
        try:
            report = project_case_graph(case, session_factory=session_factory,
                                        graph_session_factory=graph_session_factory, stop=stop)
        except ProjectionStale:
            with _lock:
                state = _states[case]
                state.running = False
                state.next_due = clock() + STALE_RETRY_SECONDS
                if state.request_generation != generation:
                    # Imports are still arriving. Retrying in a few seconds
                    # would redraw the case continuously and never finish,
                    # slowing the imports themselves; wait for a quiet
                    # interval or the maximum deferral from now.
                    state.first_requested = clock()
                state.last_outcome = "stale"
            results.append(dict(case_id=case, outcome="stale"))
            continue
        except ProjectionStopped:
            with _lock:
                _states[case].running = False
            results.append(dict(case_id=case, outcome="stopped"))
            continue
        except Exception as error:
            message = str(error) or type(error).__name__
            with _lock:
                state = _states[case]
                state.running = False
                state.attempts += 1
                delay = retry_delay(state.attempts)
                state.next_due = clock() + delay
                state.last_error = message[:500]
                state.last_outcome = "failed"
                attempts = state.attempts
            if attempts == 1:
                log.exception("Ledger graph projection failed for case %s; retrying in %ss", case, int(delay))
            else:
                log.warning("Ledger graph projection failed for case %s (attempt %s); retrying in %ss: %s",
                            case, attempts, int(delay), message)
            try:
                with graph_session_factory() as graph:
                    record_failure(graph, case, error=message, attempts=attempts, delay=delay)
            except Exception:
                pass  # The graph may be what is down; the in-process status still says why.
            results.append(dict(case_id=case, outcome="failed", attempts=attempts, retry_in=delay,
                                error=message[:500]))
            continue
        with _lock:
            state = _states[case]
            state.running = False
            if state.request_generation == generation:
                # Nothing new arrived while this ran; the case is caught up.
                _states.pop(case, None)
            else:
                state.first_requested = state.last_requested
                state.attempts = 0
                state.next_due = 0.0
                state.last_error = None
                state.last_outcome = report.get("outcome")
        if "skipped" in report:
            results.append(dict(case_id=case, outcome="skipped", reason=report["skipped"]))
            continue
        _notify_identity_graph(case)
        _notify_summary_check(case)
        results.append(dict(case_id=case, **{k: report[k] for k in ("outcome", "transaction_count", "digest")}))
    return results


def _notify_identity_graph(case_id) -> None:
    try:
        from services.financial.identity_graph import payment_nodes_changed
        payment_nodes_changed(case_id)
        directory = _serving_dir[0]
        if directory is not None:
            # The sweep runs in the web workers: they see this stamp move (projected_since_last_look).
            stamp = directory / "projected" / _case_name(case_id)
            stamp.touch()
            os.utime(stamp)
    except Exception:  # pragma: no cover
        log.exception("Could not wake the reviewed identity sweep for case %s", case_id)


def _notify_summary_check(case_id) -> None:
    """The ledger changed: check the case's entity summaries against it (services.summary_ledger_check)."""
    try:
        from services.summary_ledger_check import schedule_case_check
        schedule_case_check(case_id)
    except Exception:  # pragma: no cover
        log.exception("Could not schedule the summary ledger check for case %s", case_id)


async def follow_up_round(session_factory=None, graph_session_factory=None) -> list[dict]:
    """Run :func:`run_due` off the event loop; on cancellation stop between statements."""
    stop = threading.Event()
    work = asyncio.create_task(asyncio.to_thread(run_due, session_factory, graph_session_factory, stop=stop))
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        stop.set()
        await work
        raise


def pending_state(case_id) -> Optional[dict]:
    with _lock:
        state = _states.get(str(case_id))
        if state is None:
            return None
        remaining = max(state.next_due - time.monotonic(), 0.0) if state.next_due else 0.0
        return dict(requested=state.first_requested is not None, running=state.running, attempts=state.attempts,
                    last_error=state.last_error, retry_in_seconds=round(remaining, 1), last_outcome=state.last_outcome)


def follow_up_status(db, case_id, *, graph_session_factory=None) -> dict:
    """What the graph holds for this case, against what the ledger now says.

    ``current``: the marker matches the ledger.  ``pending``: a redraw is due or
    running.  ``retrying``: the last attempt failed; ``last_error`` says why and
    ``retry_in_seconds`` when it runs again.  ``not_projected``: the case has
    admitted rows and has never been drawn (run the backfill).  ``not_needed``:
    no admitted rows and nothing drawn.  ``unavailable``: the graph could not be
    read; the ledger is unaffected.
    """
    case_id = UUID(str(case_id))
    fingerprint = ledger_fingerprint(db, case_id)
    admitted = int(db.scalar(select(func.count()).select_from(FinancialTransaction).where(
        FinancialTransaction.case_id == case_id, FinancialTransaction.ledger_status == "admitted")) or 0)
    local = pending_state(case_id)
    if local is None:
        handed = handed_off_request(case_id)
        if handed is not None:
            local = dict(requested=True, running=False, attempts=int(handed.get("attempts") or 0),
                         last_error=handed.get("last_error"), retry_in_seconds=None, last_outcome=None)
    result = dict(case_id=str(case_id), admitted_transactions=admitted, projected_transactions=None,
                  completed_at=None, last_error=(local or {}).get("last_error"),
                  attempts=(local or {}).get("attempts", 0),
                  retry_in_seconds=(local or {}).get("retry_in_seconds"))
    graph_session_factory = graph_session_factory or _default_graph_session
    try:
        with graph_session_factory() as graph:
            marker = read_marker(graph, case_id)
    except Exception:
        result["status"] = "unavailable"
        return result
    if marker:
        result.update(projected_transactions=marker.get("transaction_count"),
                      completed_at=marker.get("completed_at"), refusal_count=marker.get("refusal_count"))
        if not result["last_error"] and marker.get("status") == "retrying":
            result.update(last_error=marker.get("last_error"), attempts=marker.get("failed_attempts") or 0,
                          next_attempt_at=marker.get("next_attempt_at"))
    if local and local.get("attempts"):
        result["status"] = "retrying"
    elif marker and marker.get("status") == "retrying":
        result["status"] = "retrying"
    elif marker and marker.get("status") == "current" and marker.get("ledger_fingerprint") == fingerprint:
        result["status"] = "current"
    elif local and local.get("requested"):
        result["status"] = "pending"
    elif marker and marker.get("completed_at"):
        result["status"] = "pending"
    elif admitted:
        result["status"] = "not_projected"
    else:
        result["status"] = "not_needed"
    return result


def _reset_for_tests() -> None:
    with _lock:
        _states.clear()
    _last_drift_scan[0] = float("-inf")
    _indexes_ensured[0] = False
    _handoff_dir[0] = None
    _serving_dir[0] = None
    _stamps_seen.clear()
