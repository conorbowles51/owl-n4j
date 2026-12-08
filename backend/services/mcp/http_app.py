"""Streamable HTTP ASGI mount for the Loupe read-only MCP server at ``/api/mcp``.

Mounts identically on:
- ``backend/main.py`` (Linux Google Cloud production behind nginx, ``--workers 2``), and
- ``backend/services/mcp/dev_app.py`` (local Windows testing against Docker).

Both ``/api/mcp`` and ``/api/mcp/`` are registered directly as raw ASGI routes so
POST requests never hit a 307 trailing-slash redirect. Every request requires a
valid ``Authorization: Bearer <loupe_pat_... or JWT>`` header before reaching
``StreamableHTTPSessionManager``.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Callable, ContextManager

import anyio
from fastapi import FastAPI
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from services.mcp.auth import (
    McpAuthError,
    authenticate_bearer_token,
    reset_current_principal,
    set_current_principal,
)
from services.mcp.server import mcp_server


def _extract_bearer(scope: Scope) -> str | None:
    for raw_name, raw_value in scope.get("headers") or ():
        if raw_name.lower() == b"authorization":
            value = raw_value.decode("latin-1").strip()
            if value.lower().startswith("bearer "):
                return value[7:].strip()
            return None
    return None


class AuthenticatedMcpASGIApp:
    """Raw ASGI endpoint enforcing Loupe Bearer auth (PAT or JWT) before MCP handling."""

    def __init__(
        self,
        server=mcp_server,
        *,
        session_factory: Callable[[], ContextManager[Session]] | None = None,
        touch_last_used: bool = True,
    ) -> None:
        self._server = server
        self._session_factory = session_factory
        self._touch_last_used = touch_last_used
        # Ensure the lazy StreamableHTTPSessionManager is constructed before lifespan starts.
        self._server.streamable_http_app()

    @property
    def session_manager(self):
        return self._server.session_manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        token = _extract_bearer(scope)
        try:
            principal = await anyio.to_thread.run_sync(
                lambda: authenticate_bearer_token(
                    token,
                    session_factory=self._session_factory,
                    touch_last_used=self._touch_last_used,
                )
            )
        except McpAuthError as exc:
            headers = {"WWW-Authenticate": 'Bearer realm="Loupe MCP"'} if exc.status_code == 401 else None
            response = JSONResponse(
                status_code=exc.status_code,
                content={"error": exc.message},
                headers=headers,
            )
            await response(scope, receive, send)
            return

        ctx_token = set_current_principal(principal)
        try:
            await self._server.session_manager.handle_request(scope, receive, send)
        finally:
            reset_current_principal(ctx_token)


_DEFAULT_ASGI_APP: AuthenticatedMcpASGIApp | None = None


def get_mcp_asgi_app() -> AuthenticatedMcpASGIApp:
    global _DEFAULT_ASGI_APP
    if _DEFAULT_ASGI_APP is None:
        _DEFAULT_ASGI_APP = AuthenticatedMcpASGIApp(mcp_server)
    return _DEFAULT_ASGI_APP


def mount_mcp_on_app(
    app: FastAPI,
    *,
    path: str = "/api/mcp",
    asgi_app: AuthenticatedMcpASGIApp | None = None,
) -> AuthenticatedMcpASGIApp:
    """Register both ``path`` and ``path/`` on ``app`` with zero 307 redirects."""
    endpoint = asgi_app or get_mcp_asgi_app()
    clean = path.rstrip("/")
    methods = ["GET", "POST", "DELETE"]
    app.router.routes.append(Route(clean, endpoint=endpoint, methods=methods))
    app.router.routes.append(Route(clean + "/", endpoint=endpoint, methods=methods))
    return endpoint


@asynccontextmanager
async def mcp_lifespan(asgi_app: AuthenticatedMcpASGIApp | None = None):
    """Run the MCP ``StreamableHTTPSessionManager`` lifecycle inside FastAPI's lifespan."""
    endpoint = asgi_app or get_mcp_asgi_app()
    async with endpoint.session_manager.run():
        yield
