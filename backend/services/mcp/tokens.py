"""Revocable Personal Access Tokens (PATs) for external MCP clients.

Tokens are prefixed ``loupe_pat_``, generated with 256 bits of CSPRNG entropy,
and stored only as SHA-256 hex digests in ``user_api_tokens``. Every verified
token resolves back to its owning ``User`` and inherits the same account status
(``is_active``, admin two-step enrolment) and ``CaseMembership`` checks as
interactive sessions.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from postgres.models.api_token import UserApiToken
from postgres.models.user import User
from services import two_step

TOKEN_PREFIX = "loupe_pat_"
DEFAULT_SCOPES = "mcp:read"
MAX_NAME_LENGTH = 120
MAX_EXPIRES_DAYS = 3650
LAST_USED_TOUCH_INTERVAL = timedelta(minutes=5)


class TokenAuthError(Exception):
    """Raised when a Personal Access Token is invalid, expired, revoked, or blocked."""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_pat(raw_token: str | None) -> bool:
    return bool(raw_token and raw_token.startswith(TOKEN_PREFIX))


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def serialize_token(row: UserApiToken) -> dict[str, Any]:
    now = _utcnow()
    expires = _as_utc(row.expires_at)
    revoked = _as_utc(row.revoked_at)
    if revoked is not None:
        state = "revoked"
    elif expires is not None and expires <= now:
        state = "expired"
    else:
        state = "active"
    return {
        "id": str(row.id),
        "name": row.name,
        "token_prefix": row.token_prefix,
        "scopes": row.scopes,
        "state": state,
        "created_at": _as_utc(row.created_at).isoformat() if row.created_at else None,
        "expires_at": expires.isoformat() if expires else None,
        "last_used_at": _as_utc(row.last_used_at).isoformat() if row.last_used_at else None,
        "revoked_at": revoked.isoformat() if revoked else None,
    }


def create_token(
    db: Session,
    user: User,
    *,
    name: str,
    expires_in_days: int | None = 90,
    scopes: str = DEFAULT_SCOPES,
) -> tuple[UserApiToken, str]:
    clean_name = " ".join((name or "").split())
    if not clean_name:
        raise ValueError("Token name is required.")
    if len(clean_name) > MAX_NAME_LENGTH:
        raise ValueError(f"Token name must be at most {MAX_NAME_LENGTH} characters.")
    expires_at: datetime | None = None
    if expires_in_days is not None:
        days = int(expires_in_days)
        if days < 1 or days > MAX_EXPIRES_DAYS:
            raise ValueError(f"expires_in_days must be between 1 and {MAX_EXPIRES_DAYS}.")
        expires_at = _utcnow() + timedelta(days=days)

    raw_token = f"{TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
    digest = hash_token(raw_token)
    display_prefix = raw_token[:18]

    row = UserApiToken(
        id=uuid.uuid4(),
        user_id=user.id,
        name=clean_name,
        token_prefix=display_prefix,
        token_hash=digest,
        scopes=(scopes or DEFAULT_SCOPES).strip() or DEFAULT_SCOPES,
        created_at=_utcnow(),
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()
    return row, raw_token


def list_tokens(db: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = (
        db.query(UserApiToken)
        .filter(UserApiToken.user_id == user_id)
        .order_by(UserApiToken.created_at.desc())
        .all()
    )
    return [serialize_token(r) for r in rows]


def revoke_token(db: Session, user_id: uuid.UUID, token_id: uuid.UUID) -> UserApiToken:
    row = (
        db.query(UserApiToken)
        .filter(UserApiToken.id == token_id, UserApiToken.user_id == user_id)
        .first()
    )
    if row is None:
        raise KeyError("Token not found.")
    if row.revoked_at is None:
        row.revoked_at = _utcnow()
        db.flush()
    return row


def verify_pat(
    db: Session,
    raw_token: str,
    *,
    touch_last_used: bool = False,
) -> tuple[User, UserApiToken]:
    """Validate a raw PAT and return ``(User, UserApiToken)`` or raise ``TokenAuthError``."""
    if not is_pat(raw_token):
        raise TokenAuthError("Invalid personal access token format.", status_code=401)
    digest = hash_token(raw_token)
    row = db.query(UserApiToken).filter(UserApiToken.token_hash == digest).first()
    if row is None or not hmac.compare_digest(row.token_hash, digest):
        raise TokenAuthError("Invalid personal access token.", status_code=401)
    if row.revoked_at is not None:
        raise TokenAuthError("This personal access token has been revoked.", status_code=401)
    now = _utcnow()
    expires = _as_utc(row.expires_at)
    if expires is not None and expires <= now:
        raise TokenAuthError("This personal access token has expired.", status_code=401)

    user = db.get(User, row.user_id)
    if user is None:
        raise TokenAuthError("Token owner account not found.", status_code=401)
    if not user.is_active:
        raise TokenAuthError("User account is deactivated.", status_code=403)
    if two_step.must_enrol(db, user):
        raise TokenAuthError(two_step.MUST_ENROL, status_code=403)

    if touch_last_used:
        last_used = _as_utc(row.last_used_at)
        if last_used is None or (now - last_used) >= LAST_USED_TOUCH_INTERVAL:
            try:
                row.last_used_at = now
                db.commit()
            except Exception:
                db.rollback()

    return user, row
