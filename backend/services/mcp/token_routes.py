"""Standalone Personal Access Token & dev-login FastAPI routes (Windows-safe, no ``routers/__init__`` import).

Mounted by ``services.mcp.dev_app`` for local Windows testing without loading
Linux-only background sweeps or ``routers/graph.py`` (``fcntl``). Production
``routers/auth.py`` exposes the identical ``/api/auth/tokens`` endpoints.
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy.orm import Session

from postgres.models.user import User
from postgres.session import get_db
from services import two_step
from services.auth_service import auth_service
from services.mcp import tokens as pat_service

router = APIRouter(prefix="/api/auth", tags=["authentication"])
_security = HTTPBearer(auto_error=False)


class CreateApiTokenRequest(BaseModel):
    name: str
    expires_in_days: int | None = 90


def _no_store(payload: dict) -> JSONResponse:
    return JSONResponse(content=payload, headers={"Cache-Control": "no-store"})


def _current_db_user_from_jwt(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_security),
    db: Session = Depends(get_db),
) -> User:
    token = None
    if credentials and credentials.credentials and credentials.credentials not in {"null", "undefined"}:
        token = credentials.credentials
    elif request:
        token = request.cookies.get("access_token")
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing token")
    try:
        data = auth_service["verify_access_token"](token)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    username = data.get("username") if isinstance(data, dict) else None
    user = db.query(User).filter(User.email == username).first() if username else None
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="User account is deactivated")
    if two_step.must_enrol(db, user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=two_step.MUST_ENROL)
    return user


@router.get("/tokens")
def list_api_tokens(account: User = Depends(_current_db_user_from_jwt), db: Session = Depends(get_db)):
    return _no_store({"tokens": pat_service.list_tokens(db, account.id)})


@router.post("/tokens")
def create_api_token(
    body: CreateApiTokenRequest,
    account: User = Depends(_current_db_user_from_jwt),
    db: Session = Depends(get_db),
):
    try:
        row, raw_token = pat_service.create_token(
            db,
            account,
            name=body.name,
            expires_in_days=body.expires_in_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    db.commit()
    return _no_store({"token": raw_token, "record": pat_service.serialize_token(row)})


@router.delete("/tokens/{token_id}")
def revoke_api_token(
    token_id: str,
    account: User = Depends(_current_db_user_from_jwt),
    db: Session = Depends(get_db),
):
    try:
        parsed_id = uuid.UUID(token_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid token ID.") from exc
    try:
        row = pat_service.revoke_token(db, account.id, parsed_id)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Token not found.") from exc
    db.commit()
    return _no_store({"revoked": True, "record": pat_service.serialize_token(row)})
