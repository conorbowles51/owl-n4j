"""Authentication and per-case RBAC for the Loupe MCP server.

Every HTTP request to ``/api/mcp`` authenticates via ``Authorization: Bearer <token>``,
accepting either:
- A Loupe revocable Personal Access Token (``loupe_pat_...``), or
- A standard Loupe sign-in JWT issued by ``POST /api/auth/login``.

Both paths resolve to an active ``User`` row, enforce admin two-step enrolment
requirements, and bind an async-safe ``ContextVar`` for the duration of the
request. Every case-scoped MCP tool then enforces ``check_case_access(..., ("case", "view"))``
in a fresh read-only Postgres transaction before touching any datastore.
"""
from __future__ import annotations

import contextvars
import uuid
from dataclasses import dataclass
from typing import Any, Callable, ContextManager

from sqlalchemy.orm import Session

from postgres.models.enums import GlobalRole
from postgres.models.user import User
from services import password_sessions, two_step
from services.auth_service import auth_service
from services.case_service import CaseAccessDenied, CaseNotFound, check_case_access, is_super_admin
from services.mcp import tokens as pat_service


@dataclass(frozen=True)
class McpPrincipal:
    user_id: uuid.UUID
    email: str
    name: str
    global_role: GlobalRole
    token_kind: str  # "pat" | "jwt"
    token_id: str | None = None

    @property
    def is_super_admin(self) -> bool:
        return self.global_role == GlobalRole.super_admin


class McpAuthError(Exception):
    """Authentication or authorization failure for an MCP request or tool call."""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


_CURRENT_PRINCIPAL: contextvars.ContextVar[McpPrincipal | None] = contextvars.ContextVar(
    "loupe_mcp_principal",
    default=None,
)


def set_current_principal(principal: McpPrincipal | None) -> contextvars.Token[McpPrincipal | None]:
    return _CURRENT_PRINCIPAL.set(principal)


def reset_current_principal(token: contextvars.Token[McpPrincipal | None]) -> None:
    _CURRENT_PRINCIPAL.reset(token)


def get_current_principal() -> McpPrincipal:
    principal = _CURRENT_PRINCIPAL.get()
    if principal is None:
        raise McpAuthError(
            "Authentication required. Send an Authorization: Bearer <token> header using a Loupe Personal Access Token or sign-in JWT.",
            status_code=401,
        )
    return principal


def authenticate_bearer_token(
    raw_token: str | None,
    *,
    session_factory: Callable[[], ContextManager[Session]] | None = None,
    touch_last_used: bool = True,
) -> McpPrincipal:
    """Validate a Bearer token (PAT or JWT) and return an ``McpPrincipal``."""
    token = (raw_token or "").strip()
    if not token or token in {"null", "undefined"}:
        raise McpAuthError(
            "Missing Bearer token. Provide Authorization: Bearer <loupe_pat_... or JWT>.",
            status_code=401,
        )

    if session_factory is None:
        from postgres.session import _get_session_local

        session_factory = _get_session_local()

    if pat_service.is_pat(token):
        with session_factory() as db:
            try:
                user, row = pat_service.verify_pat(db, token, touch_last_used=touch_last_used)
            except pat_service.TokenAuthError as exc:
                raise McpAuthError(exc.message, status_code=exc.status_code) from exc
            return McpPrincipal(
                user_id=user.id,
                email=user.email,
                name=user.name,
                global_role=user.global_role,
                token_kind="pat",
                token_id=str(row.id),
            )

    # Standard Loupe JWT path
    try:
        payload = auth_service["verify_access_token"](token)
    except Exception as exc:
        raise McpAuthError(f"Invalid or expired token: {exc}", status_code=401) from exc

    username = payload.get("username") if isinstance(payload, dict) else None
    if not username:
        raise McpAuthError("Invalid token payload.", status_code=401)

    with session_factory() as db:
        user = db.query(User).filter(User.email == username).first()
        if user is None:
            raise McpAuthError("User account not found.", status_code=401)
        if not user.is_active:
            raise McpAuthError("User account is deactivated.", status_code=403)
        if user.password_changed_at is not None:
            changed = user.password_changed_at
            if changed.tzinfo is None:
                from datetime import timezone as _tz
                changed = changed.replace(tzinfo=_tz.utc)
            if password_sessions.issued_before_change(payload.get("issued_at"), changed.timestamp()):
                raise McpAuthError(
                    "This sign-in ended when the password was changed. Sign in again or create a new Personal Access Token.",
                    status_code=401,
                )
        if two_step.must_enrol(db, user):
            raise McpAuthError(two_step.MUST_ENROL, status_code=403)
        return McpPrincipal(
            user_id=user.id,
            email=user.email,
            name=user.name,
            global_role=user.global_role,
            token_kind="jwt",
        )


def parse_case_uuid(case_id: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(case_id).strip())
    except (ValueError, AttributeError) as exc:
        raise ValueError(
            f"Invalid case_id {case_id!r}. Call list_cases first to obtain a valid case UUID."
        ) from exc


def require_case_view(
    db: Session,
    case_id: str,
    principal: McpPrincipal | None = None,
) -> tuple[uuid.UUID, User]:
    """Verify the authenticated user is still active and has ``('case', 'view')`` on ``case_id``."""
    who = principal or get_current_principal()
    case_uuid = parse_case_uuid(case_id)
    user = db.get(User, who.user_id)
    if user is None or not user.is_active:
        raise McpAuthError("User account is inactive or no longer exists.", status_code=403)
    if two_step.must_enrol(db, user):
        raise McpAuthError(two_step.MUST_ENROL, status_code=403)
    try:
        check_case_access(db, case_uuid, user, required_permission=("case", "view"))
    except CaseNotFound as exc:
        raise LookupError(f"Case {case_uuid} was not found. Call list_cases to see accessible cases.") from exc
    except CaseAccessDenied as exc:
        raise McpAuthError(f"You do not have view access to case {case_uuid}.", status_code=403) from exc
    return case_uuid, user


def list_accessible_cases(
    db: Session,
    principal: McpPrincipal | None = None,
    *,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    """Return all cases the authenticated user can open (using ``case_service`` rules)."""
    from services.case_service import get_user_role_for_case, list_cases_for_user

    who = principal or get_current_principal()
    user = db.get(User, who.user_id)
    if user is None or not user.is_active:
        raise McpAuthError("User account is inactive or no longer exists.", status_code=403)
    if two_step.must_enrol(db, user):
        raise McpAuthError(two_step.MUST_ENROL, status_code=403)

    super_admin = is_super_admin(user)
    rows = list_cases_for_user(db, user, include_all=super_admin)
    out: list[dict[str, Any]] = []
    for case, membership, _owner in rows:
        is_archived = bool(getattr(case, "archived", False))
        if is_archived and not include_archived:
            continue
        out.append({
            "case_id": str(case.id),
            "name": case.title,
            "description": case.description,
            "status": getattr(case, "status", None),
            "archived": is_archived,
            "role": get_user_role_for_case(membership, super_admin),
            "updated_at": case.updated_at.isoformat() if getattr(case, "updated_at", None) else None,
        })
    return out
