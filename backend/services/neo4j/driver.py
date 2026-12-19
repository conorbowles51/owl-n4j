"""
Neo4j Driver — shared singleton connection and low-level query helpers.

Every domain service (graph, entity, financial, …) imports `driver` from here
and calls `driver.session()` to run Cypher queries.
"""

import json
import logging
import math
from typing import Any, Dict, List, Optional

from neo4j import READ_ACCESS, GraphDatabase, unit_of_work
from neo4j.exceptions import AuthError, Neo4jError

from config import NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD

logger = logging.getLogger(__name__)


def active_node_predicate(alias: str, case_scoped: bool = True) -> str:
    """Cypher predicate for nodes that belong to the active investigation graph."""
    clauses = [
        # The evidence engine's per-case write lock (IngestionCaseWriteLock) carries the case id; locks written
        # before it was marked a system node showed in the Graph (demo and Fraud 2 cases, 17-19 Dec).
        f"NONE(label IN labels({alias}) WHERE label IN ['RecycleBin', 'RecycleBinItem', 'IngestionCaseWriteLock'])",
        f"coalesce({alias}.system_node, false) <> true",
    ]
    if case_scoped:
        clauses.insert(0, f"{alias}.case_id = $case_id")
    return " AND ".join(clauses)


def run_packed(session, query: str, columns, **params) -> List[Dict]:
    """Run a query and return its rows as dicts, sent by the database as one record.

    The driver builds a record object for every row it receives. For BNB2's 89,862 graph links that took
    8-12 s of the request while the database had finished in about 1 s. Collected into one list in the
    database, the same rows arrive in the same order in 1.2 s (BNB2's whole Timeline: 3.3-4.3 s -> 2.6-3.2 s).
    The query must return exactly ``columns``; an ORDER BY inside it keeps its order.
    """
    packed = session.run(
        f"CALL {{ {query} }} RETURN collect([{', '.join(columns)}]) AS rows",
        **params,
    ).single()
    return [dict(zip(columns, row)) for row in (packed["rows"] if packed else [])]


# ── Utility helpers ────────────────────────────────────────────────────────


def parse_json_field(value: Optional[str]) -> Optional[List]:
    """Parse a JSON string field into a Python list."""
    if not value:
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None


def safe_float(value, default=0) -> float:
    """Convert a value to float, returning default if it's None, NaN, or invalid."""
    if value is None:
        return default
    try:
        f = float(value)
        return default if math.isnan(f) or math.isinf(f) else round(f, 2)
    except (TypeError, ValueError):
        return default


# ── Bounded reads ──────────────────────────────────────────────────────────


def is_transaction_timeout(exc: BaseException) -> bool:
    """True when Neo4j ended the transaction at its time limit (db.transaction.timeout)."""
    return isinstance(exc, Neo4jError) and "TransactionTimedOut" in (exc.code or "")


# Session fetch size for a read of every row: the server sends the whole result
# at once and ends its transaction, so a busy client converting rows slowly is
# not cut off by db.transaction.timeout. Measured on the deployed server
# (d5b330d1 transactions, 27,926 rows read over 57 s): batches of 1000 ended at
# the time limit, the whole result at once read every row.
WHOLE_RESULT = -1


def read_all_rows(session, query: str, **params) -> list:
    """Read every row of a query before the caller converts any of them.

    The server keeps a transaction open while its rows are being read and ends
    it at db.transaction.timeout (25 s on the deployed server; a client timeout
    cannot exceed it), so per-row work done while reading counts against that
    limit. A transaction ended at the limit is retried once, as Neo4j advises;
    a second timeout is raised to the caller. The rows are always all of them.
    Open the session with fetch_size=WHOLE_RESULT so the limit covers only the
    server's own work.
    """
    try:
        return list(session.run(query, **params))
    except Exception as exc:
        if not is_transaction_timeout(exc):
            raise
        logger.warning("Neo4j read reached the transaction time limit; retrying once")
        return list(session.run(query, **params))


# ── Driver singleton ───────────────────────────────────────────────────────


NO_PASSWORD = 'NEO4J_PASSWORD is not set, so Neo4j was not contacted (a guessed password locks the user out)'


class _RefusingDriver:
    """Stands in for the driver when NEO4J_PASSWORD is unset: every use raises the AuthError a wrong password
    would raise, without opening a connection to the server."""

    def session(self, **kwargs):
        raise AuthError(NO_PASSWORD)

    def verify_connectivity(self, **kwargs):
        raise AuthError(NO_PASSWORD)

    def execute_query(self, *args, **kwargs):
        raise AuthError(NO_PASSWORD)

    def close(self):
        pass


def open_driver(uri=None, user=None, password=None):
    """GraphDatabase.driver for the configured server, or a refusing stand-in when no password is configured."""
    password = NEO4J_PASSWORD if password is None else password
    if not password:
        logger.warning(NO_PASSWORD)
        return _RefusingDriver()
    return GraphDatabase.driver(uri or NEO4J_URI, auth=(user or NEO4J_USER, password))


class Neo4jDriver:
    """Thin wrapper around the Neo4j Python driver (singleton)."""

    _instance = None
    _driver = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if self._driver is None:
            self._driver = open_driver()
            self._ensure_case_id_index()

    def _ensure_case_id_index(self):
        try:
            with self._driver.session() as session:
                session.run(
                    "CREATE INDEX node_case_id IF NOT EXISTS FOR (n) ON (n.case_id)"
                )
        except Exception:
            pass
        try:
            with self._driver.session() as session:
                session.run(
                    "CREATE INDEX deleted_item_file IF NOT EXISTS FOR (n:DeletedItem) ON (n.casebin_file_id)"
                )
        except Exception:
            pass

    def close(self):
        if self._driver:
            self._driver.close()
            self._driver = None

    def session(self, **kwargs):
        """Return a Neo4j session (use as context manager)."""
        return self._driver.session(**kwargs)

    # ── Low-level query execution ──────────────────────────────────────

    def run_cypher(self, query: str, params: Optional[Dict] = None) -> List[Dict]:
        """Run a Cypher query and return results as list of dicts."""
        with self._driver.session() as session:
            def work(tx):
                result = tx.run(query, params or {})
                return [dict(r) for r in result]
            return session.execute_write(work)

    def run_cypher_read(self, query: str, params: Optional[Dict] = None) -> List[Dict]:
        """Run a Cypher query in a READ session and transaction: the database refuses any write it attempts."""
        with self._driver.session(default_access_mode=READ_ACCESS) as session:
            def work(tx):
                result = tx.run(query, params or {})
                return [dict(r) for r in result]
            return session.execute_read(work)

    def run_cypher_read_bounded(
        self,
        query: str,
        params: Optional[Dict] = None,
        *,
        max_rows: int,
        timeout_seconds: float,
    ) -> tuple:
        """READ session and transaction with a database time limit; returns (rows, truncated).

        Stops after ``max_rows`` and reports truncated=True when a further row exists, so a cut answer
        is never presented as the whole one.
        """
        with self._driver.session(default_access_mode=READ_ACCESS) as session:
            @unit_of_work(timeout=timeout_seconds)
            def work(tx):
                rows: List[Dict] = []
                for record in tx.run(query, params or {}):
                    if len(rows) == max_rows:
                        return rows, True
                    rows.append(dict(record))
                return rows, False
            return session.execute_read(work)

    def validate_cypher_batch(self, queries: List[str]) -> List[str]:
        """Dry-run a batch of Cypher queries (always rolls back). Returns error list."""
        errors: List[str] = []
        if not queries:
            return errors
        with self._driver.session() as session:
            tx = session.begin_transaction()
            try:
                for idx, query in enumerate(queries):
                    q = (query or "").strip()
                    if not q:
                        continue
                    try:
                        tx.run(q)
                    except Exception as e:
                        errors.append(f"Query {idx + 1} failed sanity check: {e}")
                tx.rollback()
            except Exception:
                tx.rollback()
                raise
        return errors

    def execute_cypher_batch(self, queries: List[str]) -> int:
        """Execute a batch of Cypher queries in a single transaction."""
        if not queries:
            return 0
        executed = 0
        with self._driver.session() as session:
            tx = session.begin_transaction()
            try:
                for query in queries:
                    q = (query or "").strip()
                    if not q:
                        continue
                    tx.run(q)
                    executed += 1
                tx.commit()
            except Exception:
                tx.rollback()
                raise
        return executed

    def clear_graph(self) -> None:
        """Delete all nodes and relationships from the graph."""
        with self._driver.session() as session:
            session.run("MATCH (n) DETACH DELETE n")

    def delete_case_data(self, case_id: str) -> Dict[str, Any]:
        """Delete all nodes and relationships belonging to a specific case."""
        with self._driver.session() as session:
            node_count_result = session.run(
                "MATCH (n {case_id: $case_id}) RETURN count(n) AS count",
                case_id=case_id,
            )
            node_count = node_count_result.single()["count"]

            rel_count_result = session.run(
                "MATCH ()-[r {case_id: $case_id}]->() RETURN count(r) AS count",
                case_id=case_id,
            )
            rel_count = rel_count_result.single()["count"]

            # DETACH, in batches: a node can also hold a relationship without the case id (a plain DELETE then
            # fails part-way), and the largest live case has 35,694 nodes.
            session.run(
                "MATCH ()-[r {case_id: $case_id}]->() CALL (r) { DELETE r } IN TRANSACTIONS OF 5000 ROWS",
                case_id=case_id,
            ).consume()
            session.run(
                "MATCH (n {case_id: $case_id}) CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 1000 ROWS",
                case_id=case_id,
            ).consume()

            return {
                "success": True,
                "case_id": case_id,
                "nodes_deleted": node_count,
                "relationships_deleted": rel_count,
            }


# Module-level singleton
driver = Neo4jDriver()
