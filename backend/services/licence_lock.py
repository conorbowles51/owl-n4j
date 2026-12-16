"""What the API does while the licence is not valid (licence/DESIGN.md). A no-op on a build that does not enforce one."""
import asyncio
import json
import logging
import os
import re
import signal
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from loupe_licence import LicenceLocked, client
from loupe_licence.points import api as licence_api
from loupe_licence.points import exports as licence_exports
from loupe_licence.points import startup as licence_startup

logger = logging.getLogger(__name__)
ALWAYS_OPEN = {"/", "/health", "/api/health", "/api/licence/status"}
# With the licence's export switch on: signing in, the list of cases, and a case's own export.
EXPORT_PATHS = (("*", re.compile(r"/api/auth/.*")), ("GET", re.compile(r"/api/cases/?")),
                ("*", re.compile(r"/api/cases/[0-9a-f-]{36}/exports(/.*)?")))
CHECK_SECONDS = 10


def _export_open() -> bool:
    try:
        licence_exports.require()
    except LicenceLocked:
        return False
    return True


def _is_export(method: str, path: str) -> bool:
    return any(m in ("*", method) and pattern.fullmatch(path) for m, pattern in EXPORT_PATHS)


class LicenceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] not in ("http", "websocket") or path in ALWAYS_OPEN:
            return await self.app(scope, receive, send)
        try:
            licence_api.require()
        except LicenceLocked as locked:
            if scope["type"] == "http" and _is_export(scope["method"], path) and _export_open():
                return await self.app(scope, receive, send)
            if scope["type"] == "websocket":
                await receive()
                return await send({"type": "websocket.close", "code": 4423})
            body = json.dumps({"detail": locked.message, "licence": locked.code}).encode()
            await send({"type": "http.response.start", "status": 423, "headers": [
                (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                (b"cache-control", b"no-store")]})
            return await send({"type": "http.response.body", "body": body})
        return await self.app(scope, receive, send)


def install(app: FastAPI) -> None:
    app.add_middleware(LicenceMiddleware)

    @app.exception_handler(LicenceLocked)
    async def locked_inside(_request: Request, locked: LicenceLocked):
        return JSONResponse(status_code=423, content={"detail": locked.message, "licence": locked.code})

    @app.get("/api/licence/status")
    def licence_status():
        """For the locked screen, so it needs no sign-in: whether Loupe is locked, why, and until when it is licensed."""
        status = client.status()
        status.pop("licence_id", None)
        if status["locked"]:
            status["export_open"] = _export_open()
        return status


def locked_at_start() -> bool:
    try:
        licence_startup.require()
    except LicenceLocked as locked:
        logger.warning("Loupe is locked: %s", locked.message)
        return True
    return False


async def _restart_once_open() -> None:
    while locked_at_start():
        await asyncio.sleep(CHECK_SECONDS)
    logger.warning("The licence is valid: restarting to start background work")
    os.kill(os.getpid(), signal.SIGTERM)


@asynccontextmanager
async def waiting_for_a_licence():
    """Serve the locked screen; once a licence is valid, stop so the service manager starts Loupe in full."""
    tasks = [asyncio.create_task(_restart_once_open(), name="licence-wait")]
    if _export_open():
        from services.caseport.jobs import run_forever
        tasks.append(asyncio.create_task(run_forever(), name="case-exports"))
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
