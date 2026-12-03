"""A request whose client has gone stops its database work (lx-phonespeed, 3 Dec 2026).

A route that reads for minutes kept reading after the person left the page: on 3 Dec at 01:20 UTC five copies of the
case-wide image count were running on the live database, four of them from web processes that no longer existed
(30 to 99 minutes each, at load 80). The server learns that the client has gone only if something asks it, and a
route that is busy in a database call never does.

``CancelOnDisconnectMiddleware`` asks. Once the request's body has been read (at once for a request with none), it
waits for the server's "client disconnected" message; if that comes before the response has started, it cancels the
statement running on each database connection the request holds whose transaction has written nothing
(``backend_xid`` is null: a read). Postgres stops the statement, the route fails with nobody to tell, and the
connection goes back to the pool. A transaction that has begun to write is left to finish, as before, so nothing a
person asked to save is undone because they closed the page; a response that has started is never interrupted.

``watch_engine`` ties connections to the request: a connection taken from the web pool while a request runs is the
request's until it is given back.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import threading

log = logging.getLogger(__name__)

_CURRENT: contextvars.ContextVar = contextvars.ContextVar("loupe_request_connections", default=None)
_HOLDER_KEY = "loupe_request_connections"


class _Held:
    """The database connections one request holds, and whether its response has started."""

    def __init__(self):
        self.lock = threading.Lock()
        self.connections = set()
        self.responding = False
        self.engine = None

    def add(self, dbapi_connection):
        with self.lock:
            self.connections.add(dbapi_connection)

    def discard(self, dbapi_connection):
        with self.lock:
            self.connections.discard(dbapi_connection)

    def held(self):
        with self.lock:
            return list(self.connections)


CANCEL_READS_SQL = ("SELECT count(pg_cancel_backend(pid)) FROM pg_stat_activity WHERE pid = ANY(:pids) AND "
                    "state = 'active' AND backend_xid IS NULL")


def cancel_held(held: _Held) -> int:
    """Cancels the running statement on each connection ``held`` holds whose transaction has written nothing, from a
    connection of its own; returns how many were cancelled."""
    pids = []
    for conn in held.held():
        try:
            pids.append(int(conn.info.backend_pid))
        except Exception:  # noqa: BLE001 - a connection already closed has nothing to stop
            continue
    if not pids or held.engine is None:
        return 0
    from sqlalchemy import text

    def run():
        with held.engine.connect() as c:
            n = int(c.execute(text(CANCEL_READS_SQL), {"pids": pids}).scalar() or 0)
            c.commit()
            return n
    try:
        # outside the request's context, so this connection is not counted as one of the request's
        return contextvars.Context().run(run)
    except Exception as exc:  # noqa: BLE001
        log.info("could not cancel the statements of a request whose client left: %s", exc)
        return 0


def watch_engine(engine) -> None:
    """Connections ``engine`` hands out while a request runs are counted as that request's."""
    from sqlalchemy import event

    if getattr(engine, "_loupe_request_cancel", False):
        return
    engine._loupe_request_cancel = True

    @event.listens_for(engine, "checkout")
    def _checkout(dbapi_connection, record, proxy):  # noqa: ARG001
        held = _CURRENT.get()
        if held is not None:
            held.engine = engine
            held.add(dbapi_connection)
            record.info[_HOLDER_KEY] = held

    @event.listens_for(engine, "checkin")
    def _checkin(dbapi_connection, record):
        held = record.info.pop(_HOLDER_KEY, None)
        if held is not None:
            held.discard(dbapi_connection)


def _has_body(scope) -> bool:
    headers = dict(scope.get("headers") or ())
    if b"transfer-encoding" in headers:
        return True
    try:
        return int(headers.get(b"content-length", b"0") or 0) > 0
    except ValueError:
        return True


class CancelOnDisconnectMiddleware:
    """Pure ASGI, the outermost layer, so it sees the server's own messages."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        held = _Held()
        token = _CURRENT.set(held)
        body_done = asyncio.Event()
        body_lock = asyncio.Lock()
        replay = []

        async def app_receive():
            if replay:
                return replay.pop()
            if body_done.is_set():
                return await receive()
            async with body_lock:
                if replay:
                    return replay.pop()
                message = await receive()
                if message["type"] == "http.disconnect" or not message.get("more_body"):
                    body_done.set()
                return message

        async def app_send(message):
            if message["type"] == "http.response.start":
                held.responding = True
            await send(message)

        async def watch():
            if not _has_body(scope):
                async with body_lock:
                    if not body_done.is_set():
                        message = await receive()
                        body_done.set()
                        if message["type"] != "http.disconnect":
                            replay.append(message)  # the request's empty body, kept for the route
                        elif not held.responding:
                            await _stop(scope, held)
                            return
            await body_done.wait()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    if not held.responding:
                        await _stop(scope, held)
                    return

        watcher = asyncio.ensure_future(watch())
        try:
            await self.app(scope, app_receive, app_send)
        finally:
            held.responding = True
            watcher.cancel()
            _CURRENT.reset(token)


async def _stop(scope, held):
    n = await asyncio.to_thread(cancel_held, held)
    if n:
        log.warning("client left before the answer: cancelled %d database statement(s) of %s %s", n,
                    scope.get("method"), scope.get("path"))
