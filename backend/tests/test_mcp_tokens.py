"""Tests for Personal Access Tokens (PATs), Bearer auth (PAT + JWT), and /api/auth/tokens endpoints."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from postgres.models.api_token import UserApiToken
from postgres.models.enums import GlobalRole
from postgres.models.two_step import LoginPolicy, UserTwoStep
from postgres.models.user import User
from services.auth_service import auth_service
from services.mcp import auth as mcp_auth
from services.mcp import tokens as pat_service


def _make_sqlite_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for tbl in (User.__table__, UserApiToken.__table__, UserTwoStep.__table__, LoginPolicy.__table__):
        tbl.create(bind=engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    @contextmanager
    def _factory():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    return SessionLocal, _factory


def _seed_user(db, email="alex@owl.test", role=GlobalRole.user, is_active=True):
    u = User(
        id=uuid.uuid4(),
        email=email,
        name="Alex Investigator",
        password_hash="$2b$12$fakehashplaceholder0000000000000000000000000000000000",
        global_role=role,
        is_active=is_active,
    )
    db.add(u)
    db.commit()
    return u


def test_pat_create_verify_and_revoke_lifecycle():
    SessionLocal, factory = _make_sqlite_factory()
    with factory() as db:
        user = _seed_user(db)
        row, raw = pat_service.create_token(db, user, name="Antigravity MCP", expires_in_days=30)
        db.commit()

        assert raw.startswith("loupe_pat_")
        assert row.token_hash != raw
        assert len(row.token_hash) == 64
        serialized = pat_service.serialize_token(row)
        assert "token_hash" not in serialized
        assert serialized["state"] == "active"
        assert serialized["token_prefix"] == raw[:18]

        verified_user, verified_row = pat_service.verify_pat(db, raw, touch_last_used=True)
        assert verified_user.id == user.id
        assert verified_row.id == row.id
        assert verified_row.last_used_at is not None

        # Revoke token -> subsequent verify fails
        pat_service.revoke_token(db, user.id, row.id)
        db.commit()
        with pytest.raises(pat_service.TokenAuthError) as exc:
            pat_service.verify_pat(db, raw)
        assert exc.value.status_code == 401
        assert "revoked" in exc.value.message.lower()


def test_pat_rejects_expired_inactive_and_wrong_owner_revoke():
    _, factory = _make_sqlite_factory()
    with factory() as db:
        alice = _seed_user(db, email="alice@owl.test")
        bob = _seed_user(db, email="bob@owl.test")
        row, raw = pat_service.create_token(db, alice, name="Short-lived", expires_in_days=1)
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

        with pytest.raises(pat_service.TokenAuthError) as exc:
            pat_service.verify_pat(db, raw)
        assert exc.value.status_code == 401
        assert "expired" in exc.value.message.lower()

        # Non-expired token for deactivated user -> 403
        row2, raw2 = pat_service.create_token(db, alice, name="Active token", expires_in_days=30)
        alice.is_active = False
        db.commit()
        with pytest.raises(pat_service.TokenAuthError) as exc2:
            pat_service.verify_pat(db, raw2)
        assert exc2.value.status_code == 403

        # Bob cannot revoke Alice's token
        with pytest.raises(KeyError):
            pat_service.revoke_token(db, bob.id, row2.id)


def test_authenticate_bearer_accepts_pat_and_jwt_and_rejects_stale_jwt():
    _, factory = _make_sqlite_factory()
    with factory() as db:
        user = _seed_user(db, email="neil@owl.test", role=GlobalRole.super_admin)
        _, raw_pat = pat_service.create_token(db, user, name="CLI", expires_in_days=30)
        db.commit()

    # PAT auth
    p_pat = mcp_auth.authenticate_bearer_token(raw_pat, session_factory=factory)
    assert p_pat.email == "neil@owl.test"
    assert p_pat.token_kind == "pat"
    assert p_pat.is_super_admin is True

    # JWT auth
    jwt_token = auth_service["create_access_token"]({"sub": "neil@owl.test"})
    p_jwt = mcp_auth.authenticate_bearer_token(jwt_token, session_factory=factory)
    assert p_jwt.email == "neil@owl.test"
    assert p_jwt.token_kind == "jwt"

    # Password change invalidates earlier JWT
    with factory() as db:
        u = db.query(User).filter(User.email == "neil@owl.test").first()
        u.password_changed_at = datetime.now(timezone.utc) + timedelta(seconds=10)
        db.commit()

    with pytest.raises(mcp_auth.McpAuthError) as exc:
        mcp_auth.authenticate_bearer_token(jwt_token, session_factory=factory)
    assert exc.value.status_code == 401

    # Missing / literal "null" rejected
    for bad in (None, "", "null", "undefined"):
        with pytest.raises(mcp_auth.McpAuthError) as bad_exc:
            mcp_auth.authenticate_bearer_token(bad, session_factory=factory)
        assert bad_exc.value.status_code == 401


def test_auth_tokens_http_endpoints():
    from postgres.session import get_db
    from services.mcp.token_routes import router as token_router

    SessionLocal, factory = _make_sqlite_factory()

    with factory() as db:
        _seed_user(db, email="alex@owl.test")

    jwt_token = auth_service["create_access_token"]({"sub": "alex@owl.test"})

    app = FastAPI()
    app.include_router(token_router)

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {jwt_token}"}

    # Create
    r_create = client.post("/api/auth/tokens", json={"name": "Antigravity", "expires_in_days": 60}, headers=headers)
    assert r_create.status_code == 200
    assert r_create.headers.get("cache-control") == "no-store"
    body = r_create.json()
    assert body["token"].startswith("loupe_pat_")
    token_id = body["record"]["id"]

    # List (never leaks secret)
    r_list = client.get("/api/auth/tokens", headers=headers)
    assert r_list.status_code == 200
    items = r_list.json()["tokens"]
    assert len(items) == 1
    assert items[0]["id"] == token_id
    assert "token" not in items[0]
    assert "token_hash" not in items[0]

    # Revoke
    r_del = client.delete(f"/api/auth/tokens/{token_id}", headers=headers)
    assert r_del.status_code == 200
    assert r_del.json()["revoked"] is True
    assert r_del.json()["record"]["state"] == "revoked"
