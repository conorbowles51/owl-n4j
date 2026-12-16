"""A new installation: several batches create the same graph indexes at once."""
import pytest
from neo4j.exceptions import ClientError, Neo4jError, TransientError

from app.pipeline import write_graph
from app.services import neo4j_client


def _error(code):
    make = getattr(Neo4jError, "_hydrate_neo4j", None) or Neo4jError.hydrate
    return make(code=code, message="made for the test")


@pytest.fixture
def graph(monkeypatch):
    """Answers each statement with the errors listed for it first, then succeeds."""
    class Graph:
        errors, calls, done = {}, [], []

    graph = Graph()
    graph.errors, graph.calls, graph.done = {}, [], []

    async def execute_write(query, parameters=None):
        graph.calls.append(query)
        waiting = graph.errors.get(query) or graph.errors.get("*first*")
        if waiting:
            raise waiting.pop(0)
        graph.done.append(query)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(neo4j_client, "execute_write", execute_write)
    monkeypatch.setattr(neo4j_client.asyncio, "sleep", no_wait)
    return graph


DEADLOCK = "Neo.TransientError.Transaction.DeadlockDetected"
EQUIVALENT = "Neo.ClientError.Schema.EquivalentSchemaRuleAlreadyExists"


async def test_the_race_does_not_fail_the_batch(graph):
    graph.errors["*first*"] = [_error(DEADLOCK), _error(DEADLOCK), _error(EQUIVALENT), _error(DEADLOCK)]
    await write_graph._ensure_indexes()
    # One statement was answered "already there"; every other one ran to the end.
    assert len(graph.done) == len(set(graph.calls)) - 1


async def test_a_real_schema_fault_is_still_raised(graph):
    graph.errors["CREATE INDEX x"] = [_error("Neo.ClientError.Statement.SyntaxError")]
    with pytest.raises(ClientError):
        await neo4j_client.execute_schema("CREATE INDEX x")


async def test_a_deadlock_that_never_ends_is_raised(graph):
    graph.errors["CREATE INDEX x"] = [_error(DEADLOCK) for _ in range(50)]
    with pytest.raises(TransientError):
        await neo4j_client.execute_schema("CREATE INDEX x")
    assert len(graph.calls) == neo4j_client.SCHEMA_ATTEMPTS


async def test_an_index_that_outlasts_its_allowance_is_tried_again(graph):
    late = "Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration"
    graph.errors["CREATE INDEX x"] = [_error(late), _error(late)]
    await neo4j_client.execute_schema("CREATE INDEX x")
    assert graph.done == ["CREATE INDEX x"]


async def test_an_index_that_never_fits_its_allowance_is_raised(graph):
    late = "Neo.ClientError.Transaction.TransactionTimedOutClientConfiguration"
    graph.errors["CREATE INDEX x"] = [_error(late) for _ in range(50)]
    with pytest.raises(ClientError):
        await neo4j_client.execute_schema("CREATE INDEX x")
    assert len(graph.calls) == neo4j_client.SCHEMA_ATTEMPTS
