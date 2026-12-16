import asyncio
import random
from typing import Any

from neo4j import AsyncGraphDatabase, AsyncDriver
from neo4j.exceptions import ClientError, TransientError

from app.config import settings

_driver: AsyncDriver | None = None


def get_neo4j_driver() -> AsyncDriver:
    global _driver
    if _driver is None:
        _driver = AsyncGraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_user, settings.neo4j_password),
        )
    return _driver


async def close_neo4j() -> None:
    global _driver
    if _driver is not None:
        await _driver.close()
        _driver = None


async def execute_query(
    query: str, parameters: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    driver = get_neo4j_driver()
    async with driver.session() as session:
        result = await session.run(query, parameters or {})
        return [record.data() async for record in result]


async def execute_write(
    query: str, parameters: dict[str, Any] | None = None
) -> None:
    driver = get_neo4j_driver()
    async with driver.session() as session:
        result = await session.run(query, parameters or {})
        await result.consume()


SCHEMA_ATTEMPTS = 12
_ALREADY_THERE = "Neo.ClientError.Schema.EquivalentSchemaRuleAlreadyExists"
_TIMED_OUT = "TransactionTimedOut"
_schema_lock = asyncio.Lock()


async def execute_schema(query: str) -> None:
    """Run one CREATE INDEX or CREATE CONSTRAINT ... IF NOT EXISTS.

    On an empty graph several batches, in several worker processes, create the same
    indexes at the same moment. Neo4j then answers a loser with a deadlock, or with
    "an equivalent rule already exists" in spite of IF NOT EXISTS. Neither is a fault
    in the file being read: the first is tried again, the second means it is done.
    On a loaded machine an index can also outlast its time allowance; that too is tried again.
    """
    async with _schema_lock:
        for attempt in range(1, SCHEMA_ATTEMPTS + 1):
            try:
                await execute_write(query)
                return
            except ClientError as error:
                if error.code == _ALREADY_THERE:
                    return
                if _TIMED_OUT not in (error.code or "") or attempt == SCHEMA_ATTEMPTS:
                    raise
            except TransientError:
                if attempt == SCHEMA_ATTEMPTS:
                    raise
            await asyncio.sleep(min(2.0, 0.05 * 2 ** attempt) * random.uniform(0.5, 1.0))


async def check_connection() -> bool:
    try:
        driver = get_neo4j_driver()
        async with driver.session() as session:
            await session.run("RETURN 1")
        return True
    except Exception:
        return False
