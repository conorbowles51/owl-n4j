"""A request whose client has gone stops its database statement; a response already started is never cut
(services/request_cancel.py, lx-phonespeed 3 Dec 2026). On 3 Dec five copies of the case-wide image count ran on the
live database, four from web processes that no longer existed."""
from __future__ import annotations

import asyncio
import threading
import time

import pytest

from services import request_cancel as RC


class FakeConnection:
    def __init__(self):
        self.cancelled = threading.Event()


@pytest.fixture
def fake_cancel(monkeypatch):
    """Without a database, a cancel marks the fake connections; the real one is tested against Postgres below."""
    def cancel(held):
        for c in held.held():
            if isinstance(c, FakeConnection):
                c.cancelled.set()
        return len(held.held())
    monkeypatch.setattr(RC, "cancel_held", cancel)


def _server(messages_after):
    """A server's ``receive``: the empty body, then "client disconnected" after ``messages_after`` seconds."""
    sent = []

    async def receive():
        if not sent:
            sent.append(1)
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.sleep(messages_after)
        return {"type": "http.disconnect"}
    return receive


def _run(app, scope, receive):
    out = []

    async def send(message):
        out.append(message)

    async def main():
        await RC.CancelOnDisconnectMiddleware(app)(scope, receive, send)
    asyncio.run(main())
    return out


SCOPE = {"type": "http", "method": "GET", "path": "/api/slow", "headers": []}


def test_a_statement_still_running_when_the_client_leaves_is_cancelled(fake_cancel):
    conn = FakeConnection()

    async def app(scope, receive, send):
        RC._CURRENT.get().add(conn)  # what watch_engine does when the route takes a connection
        for _ in range(100):  # the route's statement, until it is cancelled
            if conn.cancelled.is_set():
                return
            await asyncio.sleep(0.05)
    t0 = time.monotonic()
    _run(app, SCOPE, _server(0.2))
    assert conn.cancelled.is_set()
    assert time.monotonic() - t0 < 3


def test_a_response_already_started_is_not_cut(fake_cancel):
    conn = FakeConnection()

    async def app(scope, receive, send):
        RC._CURRENT.get().add(conn)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await asyncio.sleep(0.5)
        await send({"type": "http.response.body", "body": b"done"})
    out = _run(app, SCOPE, _server(0.1))
    assert not conn.cancelled.is_set()
    assert out[-1]["body"] == b"done"


def test_the_route_still_reads_its_body_when_it_has_none_and_after_the_watch_began(fake_cancel):
    got = []

    async def app(scope, receive, send):
        await asyncio.sleep(0.1)  # the watch has read the empty body by now
        got.append(await receive())
    _run(app, SCOPE, _server(5))
    assert got == [{"type": "http.request", "body": b"", "more_body": False}]


def test_a_request_with_a_body_is_watched_only_after_the_route_read_it(fake_cancel):
    chunks = [{"type": "http.request", "body": b'{"a":', "more_body": True},
              {"type": "http.request", "body": b"1}", "more_body": False}]
    conn = FakeConnection()

    async def receive():
        if chunks:
            return chunks.pop(0)
        await asyncio.sleep(0.1)
        return {"type": "http.disconnect"}
    body = []

    async def app(scope, receive_, send):
        await asyncio.sleep(0.2)  # nothing may take the body before the route
        while True:
            m = await receive_()
            body.append(m.get("body", b""))
            if not m.get("more_body"):
                break
        RC._CURRENT.get().add(conn)
        for _ in range(100):
            if conn.cancelled.is_set():
                return
            await asyncio.sleep(0.05)
    scope = dict(SCOPE, method="POST", headers=[(b"content-length", b"6")])
    _run(app, scope, receive)
    assert b"".join(body) == b'{"a":1}'
    assert conn.cancelled.is_set()


needs_pg = pytest.mark.skipif(not __import__("tests.phone_pg", fromlist=["TEMPLATE_URL"]).TEMPLATE_URL,
                              reason="Requires LOUPE_TEST_PHONE_PG_TEMPLATE_URL (a PostgreSQL database)")


def _slow_route(engine, first, sleep):
    from fastapi import FastAPI
    from sqlalchemy import text
    app = FastAPI()
    outcome = {}

    @app.get("/slow")
    def slow():
        try:
            with engine.connect() as c:
                if first:
                    c.execute(text(first))
                c.execute(text("SELECT pg_sleep(%d)" % sleep))
            outcome["ended"] = "finished"
        except Exception as exc:  # noqa: BLE001
            outcome["ended"] = type(getattr(exc, "orig", exc)).__name__
        return {}
    return app, outcome


def _leaves_once_running(engine, statement):
    """A server's ``receive``: the empty body, then "client disconnected" as soon as ``statement`` is running."""
    from sqlalchemy import text
    sent = []

    def running():
        with engine.connect() as c:
            return c.execute(text("SELECT count(*) FROM pg_stat_activity WHERE query = :q AND state = 'active'"),
                             {"q": statement}).scalar()

    async def receive():
        if not sent:
            sent.append(1)
            return {"type": "http.request", "body": b"", "more_body": False}
        for _ in range(600):
            if await asyncio.to_thread(running):
                break
            await asyncio.sleep(0.1)
        return {"type": "http.disconnect"}
    return receive


@needs_pg
def test_postgres_stops_the_statement_of_a_request_whose_client_left():
    """A real route, a real pool, a real statement: pg_sleep(30) stops within seconds of the client leaving."""
    from sqlalchemy import create_engine, text
    from tests.phone_pg import TEMPLATE_URL, sa_url

    engine = create_engine(sa_url(TEMPLATE_URL), pool_size=3)
    RC.watch_engine(engine)
    app, outcome = _slow_route(engine, None, 30)
    scope = {"type": "http", "method": "GET", "path": "/slow", "raw_path": b"/slow", "query_string": b"",
             "headers": [], "http_version": "1.1", "scheme": "http", "server": ("x", 80), "client": ("y", 1),
             "root_path": "", "app": app}
    t0 = time.monotonic()
    _run(app, scope, _leaves_once_running(engine, "SELECT pg_sleep(30)"))
    took = time.monotonic() - t0
    with engine.connect() as c:
        left = c.execute(text("SELECT count(*) FROM pg_stat_activity WHERE query = 'SELECT pg_sleep(30)' AND "
                              "state = 'active'")).scalar()
    engine.dispose()
    assert outcome["ended"] == "QueryCanceled"
    assert took < 15 and left == 0


@needs_pg
def test_a_request_that_has_begun_to_write_is_left_to_finish():
    """A transaction holding a write (here a temporary table) is not cancelled when its client leaves."""
    from sqlalchemy import create_engine
    from tests.phone_pg import TEMPLATE_URL, sa_url

    engine = create_engine(sa_url(TEMPLATE_URL), pool_size=3)
    RC.watch_engine(engine)
    app, outcome = _slow_route(engine, "CREATE TEMPORARY TABLE lx_written (x int)", 3)
    scope = {"type": "http", "method": "GET", "path": "/slow", "raw_path": b"/slow", "query_string": b"",
             "headers": [], "http_version": "1.1", "scheme": "http", "server": ("x", 80), "client": ("y", 1),
             "root_path": "", "app": app}
    _run(app, scope, _server(0.5))
    engine.dispose()
    assert outcome["ended"] == "finished"


def _route(engine, steps):
    """A route that runs ``steps`` in order: a number is a pause in Python (waiting for a thread or a connection, as
    under load), a string is a statement."""
    from fastapi import FastAPI
    from sqlalchemy import text
    app = FastAPI()
    outcome = {}

    @app.get("/slow")
    def slow():
        try:
            with engine.connect() as c:
                for step in steps:
                    if isinstance(step, (int, float)):
                        time.sleep(step)
                    else:
                        c.execute(text(step))
            outcome["ended"] = "finished"
        except Exception as exc:  # noqa: BLE001
            outcome["ended"] = type(getattr(exc, "orig", None) or exc).__name__
        return {}
    return app, outcome


def _scope(app):
    return {"type": "http", "method": "GET", "path": "/slow", "raw_path": b"/slow", "query_string": b"",
            "headers": [], "http_version": "1.1", "scheme": "http", "server": ("x", 80), "client": ("y", 1),
            "root_path": "", "app": app}


@needs_pg
def test_a_read_that_would_start_after_the_client_left_never_starts():
    """3 Dec, load 125: a count whose client left after 2 s had not reached the database yet, so there was nothing
    to cancel; it started later and ran 38 s for nobody. Here the route waits 2 s before its 30 s read."""
    from sqlalchemy import create_engine
    from tests.phone_pg import TEMPLATE_URL, sa_url

    engine = create_engine(sa_url(TEMPLATE_URL), pool_size=3)
    RC.watch_engine(engine)
    app, outcome = _route(engine, [2.0, "SELECT pg_sleep(30)"])
    t0 = time.monotonic()
    _run(app, _scope(app), _server(0.5))
    took = time.monotonic() - t0
    engine.dispose()
    assert outcome["ended"] == "ClientGone"
    assert took < 15


@needs_pg
def test_a_connection_that_has_written_goes_on_reading_after_the_client_left():
    from sqlalchemy import create_engine
    from tests.phone_pg import TEMPLATE_URL, sa_url

    engine = create_engine(sa_url(TEMPLATE_URL), pool_size=3)
    RC.watch_engine(engine)
    app, outcome = _route(engine, ["CREATE TEMPORARY TABLE lx_wrote (x int)", 1.5, "SELECT count(*) FROM lx_wrote"])
    _run(app, _scope(app), _server(0.3))
    engine.dispose()
    assert outcome["ended"] == "finished"


def test_a_route_stopped_because_its_client_left_is_one_log_line_not_a_crash(fake_cancel, caplog):
    async def app(scope, receive, send):
        while not RC._CURRENT.get().gone:
            await asyncio.sleep(0.05)
        raise RC.ClientGone("read not started")
    with caplog.at_level("INFO", logger=RC.__name__):
        _run(app, SCOPE, _server(0.1))  # does not raise
    assert any("stopped (ClientGone)" in r.getMessage() for r in caplog.records)


def test_any_other_failure_after_the_client_left_is_still_raised(fake_cancel):
    async def app(scope, receive, send):
        while not RC._CURRENT.get().gone:
            await asyncio.sleep(0.05)
        raise ValueError("a real fault")
    with pytest.raises(ValueError):
        _run(app, SCOPE, _server(0.1))


@pytest.mark.parametrize("statement, read", [
    ("SELECT 1", True),
    ("  with x AS (SELECT 1) SELECT * FROM x", True),
    ("SET lock_timeout = '1s'", True),
    ("INSERT INTO t VALUES (1)", False),
    ("WITH d AS (DELETE FROM t RETURNING *) SELECT count(*) FROM d", False),
    ("SELECT * FROM t FOR UPDATE", False),
    ("SELECT nextval('s')", False),
    ("UPDATE t SET x = 1", False),
])
def test_what_counts_as_a_read(statement, read):
    assert RC.is_read(statement) is read


def _speed_status(app, receive):
    """The status the request-speed records keep for one request through both layers, as main.py stacks them."""
    from unittest.mock import patch
    from services import request_speed as rs
    rs._queue.clear()
    with patch.object(rs._writer, "ensure_started"), patch.object(rs, "install_sql_timing"):
        stack = RC.CancelOnDisconnectMiddleware(rs.RequestSpeedMiddleware(app))
        scope = dict(SCOPE, path="/api/slow", route=None)
        out = []

        async def send(message):
            out.append(message)

        async def main():
            await stack(scope, receive, send)
        try:
            asyncio.run(main())
        except Exception:  # noqa: BLE001 - a fault still reaches the server; the record is what is checked here
            pass
    statuses = [item[5] for item in rs._queue]
    rs._queue.clear()
    return statuses


def test_the_speed_records_keep_a_stopped_request_as_client_left_not_a_server_error(fake_cancel):
    async def stopped(scope, receive, send):
        while not RC._CURRENT.get().gone:
            await asyncio.sleep(0.05)
        raise RC.ClientGone("read not started")

    async def fault(scope, receive, send):
        while not RC._CURRENT.get().gone:
            await asyncio.sleep(0.05)
        raise ValueError("a real fault")
    assert _speed_status(stopped, _server(0.1)) == [499]
    assert _speed_status(fault, _server(0.1)) == [500]
