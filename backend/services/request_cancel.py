"""A request whose client has gone stops its database work (lx-phonespeed, 3 Dec 2026).

A route that reads for minutes kept reading after the person left the page: on 3 Dec at 01:20 UTC five copies of the
case-wide image count were running on the live database, four of them from web processes that no longer existed
(30 to 99 minutes each, at load 80). The server learns that the client has gone only if something asks it, and a
route that is busy in a database call never does.

``CancelOnDisconnectMiddleware`` asks. Once the request's body has been read (at once for a request with none), it
waits for the server's "client disconnected" message. If that comes before the response has started:

- the statement running on each database connection the request holds is cancelled when its transaction has written
  nothing (``backend_xid`` is null: a read);
- from then on the request may start no new read statement on a connection that has not written. On the box under
  load a request can wait many seconds for a connection or a thread before its first statement (3 Dec, load 125: a
  count whose client left after 2 s started later and ran 38 s to an answer nobody received), so cancelling only what
  is running is not enough.

The route then fails with nobody to tell; that failure is logged in one line, not as a crash. A connection that has
written is left alone, so nothing a person asked to save is undone because they closed the page; a response that has
started is never interrupted.

``watch_engine`` ties connections to the request: a connection taken from the web pool while a request runs is the
request's until it is given back.
"""
from __future__ import annotations

import asyncio
import contextvars
import logging
import re
import threading

log = logging.getLogger(__name__)

_CURRENT: contextvars.ContextVar = contextvars.ContextVar("loupe_request_connections", default=None)
_HOLDER_KEY = "loupe_request_connections"
_WROTE_KEY = "loupe_request_wrote"
SECOND_LOOK_SECONDS = 1.0
_READ = re.compile(r"^\s*(SELECT|WITH|SHOW|EXPLAIN|SET|RESET)\b", re.I)
_WRITE_WORD = re.compile(r"\b(INSERT|UPDATE|DELETE|MERGE|COPY|LOCK|CREATE|ALTER|DROP|TRUNCATE|GRANT|NOTIFY|CALL|"
                         r"NEXTVAL|SETVAL|FOR\s+UPDATE|FOR\s+SHARE)\b", re.I)


class ClientGone(Exception):
    """A read refused because the request's client has left."""


def is_read(statement: str) -> bool:
    """A statement that cannot write: a SELECT, WITH, SHOW, EXPLAIN or SET with no word that writes or locks."""
    return bool(_READ.match(statement)) and not _WRITE_WORD.search(statement)


class _Held:
    """The database connections one request holds, and whether its response has started or its client has gone."""

    def __init__(self):
        self.lock = threading.Lock()
        self.connections = set()
        self.responding = False
        self.gone = False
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
    """Connections ``engine`` hands out while a request runs are counted as that request's, and a request whose
    client has gone starts no new read on a connection that has not written."""
    from sqlalchemy import event

    if getattr(engine, "_loupe_request_cancel", False):
        return
    engine._loupe_request_cancel = True

    @event.listens_for(engine, "checkout")
    def _checkout(dbapi_connection, record, proxy):  # noqa: ARG001
        record.info.pop(_WROTE_KEY, None)
        held = _CURRENT.get()
        if held is not None:
            held.engine = engine
            held.add(dbapi_connection)
            record.info[_HOLDER_KEY] = held

    @event.listens_for(engine, "checkin")
    def _checkin(dbapi_connection, record):
        record.info.pop(_WROTE_KEY, None)
        held = record.info.pop(_HOLDER_KEY, None)
        if held is not None:
            held.discard(dbapi_connection)

    @event.listens_for(engine, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):  # noqa: ARG001
        try:
            info = conn.connection.info
        except Exception:  # noqa: BLE001 - an invalidated connection: nothing to mark, the statement fails anyway
            return
        if info.get(_WROTE_KEY):
            return
        if not is_read(statement):
            info[_WROTE_KEY] = True
            return
        held = _CURRENT.get()
        if held is not None and held.gone and not held.responding:
            raise ClientGone("the client of this request has left; read not started")


def _has_body(scope) -> bool:
    headers = dict(scope.get("headers") or ())
    if b"transfer-encoding" in headers:
        return True
    try:
        return int(headers.get(b"content-length", b"0") or 0) > 0
    except ValueError:
        return True


def _stopped_by_us(exc: BaseException) -> bool:
    """The error is the cancel or the refusal this module causes."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, ClientGone) or type(exc).__name__ == "QueryCanceled":
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def stopped_because_client_left(exc: BaseException) -> bool:
    """``exc`` is the cancel or refusal this module caused for the current request, whose client has gone."""
    held = _CURRENT.get()
    return bool(held is not None and held.gone and _stopped_by_us(exc))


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
        except Exception as exc:
            if held.responding or not stopped_because_client_left(exc):
                raise
            log.info("client left before the answer: %s %s stopped (%s)", scope.get("method"), scope.get("path"),
                     type(exc).__name__)
        finally:
            held.responding = True
            watcher.cancel()
            _CURRENT.reset(token)


async def _stop(scope, held):
    held.gone = True
    n = await asyncio.to_thread(cancel_held, held)
    # a read that passed the check just before ``gone`` was set may reach the database a moment later
    await asyncio.sleep(SECOND_LOOK_SECONDS)
    if not held.responding:
        n += await asyncio.to_thread(cancel_held, held)
    log.warning("client left before the answer: cancelled %d running database statement(s) of %s %s; no new read "
                "starts", n, scope.get("method"), scope.get("path"))
