"""Lightweight local Windows/dev uvicorn runner for the Loupe MCP server.

Mounts the exact same ``/api/mcp`` Streamable HTTP endpoint plus ``/api/auth/login``
and ``/api/auth/tokens`` routes without importing ``backend/main.py`` or
``routers/__init__.py`` (which pull Linux-only ``fcntl`` background sweeps).

Usage (from ``backend/`` with local Docker Postgres/Neo4j/Chroma running):
    ..\\.venv\\Scripts\\python.exe -m uvicorn services.mcp.dev_app:app --host 127.0.0.1 --port 8004
"""
from __future__ import annotations

from contextlib import asynccontextmanager

import bcrypt
from fastapi import Depends, FastAPI, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from postgres.models.user import User
from postgres.session import get_db
from services import two_step
from services.auth_service import auth_service
from services.mcp.http_app import get_mcp_asgi_app, mcp_lifespan, mount_mcp_on_app
from services.mcp.server import mcp_server
from services.mcp.token_routes import router as token_router

_mcp_endpoint = get_mcp_asgi_app()


class _DevLoginRequest(BaseModel):
    username: str
    password: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with mcp_lifespan(_mcp_endpoint):
        yield


app = FastAPI(
    title="Loupe MCP Local Dev Server",
    description="Local testing runner for Loupe Streamable HTTP MCP (/api/mcp) + auth/PAT routes.",
    version="1.0.0",
    lifespan=lifespan,
)


@app.post("/api/auth/login")
def dev_login(body: _DevLoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.username.strip()).first()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    try:
        ok = bcrypt.checkpw(body.password.encode("utf-8"), user.password_hash.encode("utf-8"))
    except Exception:
        ok = False
    if not ok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    if two_step.must_enrol(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=two_step.MUST_ENROL)
    token = auth_service["create_access_token"]({"sub": user.email})
    return {"access_token": token, "token_type": "bearer", "username": user.email}


app.include_router(token_router)
mount_mcp_on_app(app, path="/api/mcp", asgi_app=_mcp_endpoint)


@app.get("/health")
async def health():
    tools = await mcp_server.list_tools()
    return {
        "status": "ok",
        "transport": "streamable-http",
        "endpoint": "/api/mcp",
        "stateless": True,
        "tool_count": len(tools),
    }
