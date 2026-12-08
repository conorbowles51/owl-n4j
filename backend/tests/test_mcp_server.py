"""End-to-end Streamable HTTP MCP protocol, tool-surface safety, RBAC, and formatting tests."""
from __future__ import annotations

import asyncio
import json
import uuid
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from postgres.models.api_token import UserApiToken
from postgres.models.case import Case
from postgres.models.case_membership import CaseMembership
from postgres.models.enums import CaseMembershipRole, GlobalRole
from postgres.models.two_step import LoginPolicy, UserTwoStep
from postgres.models.user import User
from postgres.permissions import VIEWER_PERMISSIONS
from services.mcp import bridge as mcp_bridge
from services.mcp import tokens as pat_service
from services.mcp.http_app import AuthenticatedMcpASGIApp, mcp_lifespan, mount_mcp_on_app
from services.mcp.server import build_mcp_server


FORBIDDEN_WRITE_OR_INTERNAL_TOOLS = {
    "draft_corroborate_question",
    "plan_theory_sweep",
    "read_scope_with_model",
    "propose_workspace_entry",
    "propose_dossier_change",
    "propose_judgement_call",
    "propose_entity",
    "propose_claim",
    "propose_link",
    "propose_payment_purpose",
    "propose_control_claim",
    "build_chart_artifact",
    "build_report_artifact",
    "build_table_artifact",
    "create_artifact",
    "revise_artifact",
    "request_clarification",
    "read_tool_result_page",
    "record_working_notes",
    "deep_checklist",
}

REQUIRED_INVESTIGATIVE_TOOLS = {
    "list_cases",
    "get_case_overview",
    "get_case_configuration",
    "search_graph_entities",
    "inspect_graph_schema",
    "get_entity_details",
    "get_entity_neighborhood",
    "find_paths_between_entities",
    "run_readonly_cypher",
    "get_timeline_events",
    "get_map_locations",
    "get_evidence_files",
    "search_case",
    "search_documents",
    "search_exact_words",
    "get_document_text",
    "get_interviews",
    "get_transcript",
    "get_financial_coverage",
    "get_statement_continuity",
    "get_financial_transactions",
    "analyze_financial_transactions",
    "get_money_between",
    "find_connected_payments",
    "get_trades",
    "get_financial_audit_trail",
    "phone_coverage",
    "resolve_phone_person",
    "get_phone_contacts_in_period",
    "phone_messages",
    "phone_record",
    "get_phone_movement_summary",
    "phone_places",
    "get_routine_deviations",
    "get_phone_colocation",
    "get_activity_timeline",
    "get_phone_analyses",
    "get_contact_and_money_between",
    "get_payment_conversation",
    "get_phone_money_signals",
    "list_dossiers",
    "get_dossier",
    "get_casework",
    "get_theory",
}


def _make_sqlite_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for tbl in (
        User.__table__,
        Case.__table__,
        CaseMembership.__table__,
        UserApiToken.__table__,
        UserTwoStep.__table__,
        LoginPolicy.__table__,
    ):
        tbl.create(bind=engine, checkfirst=True)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    @contextmanager
    def _factory():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    return _factory


def _mcp_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }


def _rpc(method: str, params: dict[str, Any] | None = None, req_id: int = 1) -> dict[str, Any]:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
    if params is not None:
        body["params"] = params
    return body


def test_tool_registry_is_complete_documented_and_strictly_readonly():
    server = build_mcp_server()
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}

    # Every core investigative tool exists
    missing = REQUIRED_INVESTIGATIVE_TOOLS - names
    assert not missing, f"Missing required MCP tools: {sorted(missing)}"

    # Zero write / proposal / internal LangGraph / nested-LLM tools exposed
    leaked = FORBIDDEN_WRITE_OR_INTERNAL_TOOLS & names
    assert not leaked, f"Forbidden tools exposed via MCP: {sorted(leaked)}"

    # Every tool has a cold-start description
    for tool in tools:
        assert tool.description and len(tool.description.strip()) >= 40, (
            f"Tool {tool.name} needs a clear cold-start description"
        )

    # Forensic rules resource registered
    resources = asyncio.run(server.list_resources())
    uris = {str(r.uri) for r in resources}
    assert "loupe://forensic-rules" in uris


def test_dev_app_imports_cleanly_on_windows():
    from services.mcp import dev_app

    assert dev_app.app is not None
    paths = {getattr(r, "path", None) for r in dev_app.app.router.routes}
    assert "/api/mcp" in paths
    assert "/api/mcp/" in paths
    assert "/health" in paths


def test_streamable_http_mcp_auth_rbac_and_readable_amounts(monkeypatch):
    factory = _make_sqlite_db()
    with factory() as db:
        alex = User(
            id=uuid.uuid4(),
            email="alex@owl.test",
            name="Alex",
            password_hash="x",
            global_role=GlobalRole.user,
            is_active=True,
        )
        other_owner = User(
            id=uuid.uuid4(),
            email="other@owl.test",
            name="Other",
            password_hash="x",
            global_role=GlobalRole.user,
            is_active=True,
        )
        db.add_all([alex, other_owner])
        db.flush()

        allowed_case = Case(
            id=uuid.uuid4(),
            title="Kennedy Investigation",
            description="2022 movements and finances",
            owner_user_id=alex.id,
            created_by_user_id=alex.id,
        )
        secret_case = Case(
            id=uuid.uuid4(),
            title="Unrelated Secret Case",
            description="Alex must never see this",
            owner_user_id=other_owner.id,
            created_by_user_id=other_owner.id,
        )
        db.add_all([allowed_case, secret_case])
        db.flush()
        db.add(
            CaseMembership(
                case_id=allowed_case.id,
                user_id=alex.id,
                membership_role=CaseMembershipRole.collaborator,
                permissions=VIEWER_PERMISSIONS,
                added_by_user_id=alex.id,
            )
        )
        _, raw_pat = pat_service.create_token(db, alex, name="Antigravity Test", expires_in_days=30)
        db.commit()
        allowed_id = str(allowed_case.id)
        secret_id = str(secret_case.id)

    # Stub make_agent_tools for get_financial_transactions to verify with_readable_amounts + no internal leaks
    class _FakeTool:
        def __init__(self, name: str, fn):
            self.name = name
            self._fn = fn

        def invoke(self, args: dict[str, Any]):
            return self._fn(args)

    captured_calls: list[tuple[str, dict[str, Any]]] = []

    def _fake_build_agent_tools(case_id, user_id, session_factory):
        def _fake_txns(args):
            captured_calls.append((case_id, args))
            return {
                "result_id": "res_internal_should_be_stripped",
                "status": "success",
                "summary": "Read 1 transaction.",
                "artifact": {"internal": True},
                "data": {
                    "currency": "MXN",
                    "transactions": [
                        {
                            "id": "txn-1",
                            "currency": "MXN",
                            "amount_minor": "146353683",
                            "date": "2022-05-14",
                        }
                    ],
                    "totals": {"currency": "MXN", "debits_minor": "146353683"},
                },
            }

        return [_FakeTool("get_financial_transactions", _fake_txns)]

    monkeypatch.setattr(mcp_bridge, "_build_agent_tools", _fake_build_agent_tools)
    mcp_bridge.set_session_factory_override(factory)

    server = build_mcp_server()
    asgi_app = AuthenticatedMcpASGIApp(server, session_factory=factory, touch_last_used=False)

    @contextmanager
    def _noop():
        yield

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        async with mcp_lifespan(asgi_app):
            yield

    app = FastAPI(lifespan=_lifespan)
    mount_mcp_on_app(app, path="/api/mcp", asgi_app=asgi_app)

    try:
        with TestClient(app) as client:
            # 1. Missing Bearer token -> 401
            r_unauth = client.post(
                "/api/mcp",
                json=_rpc("initialize", {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1.0"},
                }),
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                follow_redirects=False,
            )
            assert r_unauth.status_code == 401
            assert "Bearer" in r_unauth.headers.get("www-authenticate", "")

            # 2. Both /api/mcp and /api/mcp/ succeed with zero 307 redirects (stateless!)
            for endpoint in ("/api/mcp", "/api/mcp/"):
                r_init = client.post(
                    endpoint,
                    json=_rpc("initialize", {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "1.0"},
                    }),
                    headers=_mcp_headers(raw_pat),
                    follow_redirects=False,
                )
                assert r_init.status_code == 200
                init_json = r_init.json()
                assert init_json["result"]["serverInfo"]["name"] == "Loupe"
                assert "NEVER sum Neo4j graph money" in init_json["result"]["instructions"]

            # 3. tools/list works statelessly (no Mcp-Session-Id required -> multi-worker safe!)
            r_list = client.post("/api/mcp", json=_rpc("tools/list", {}, req_id=2), headers=_mcp_headers(raw_pat))
            assert r_list.status_code == 200
            listed_names = {t["name"] for t in r_list.json()["result"]["tools"]}
            assert "get_phone_movement_summary" in listed_names
            assert "get_phone_contacts_in_period" in listed_names

            # 4. list_cases returns ONLY allowed_case, never secret_case
            r_cases = client.post(
                "/api/mcp",
                json=_rpc("tools/call", {"name": "list_cases", "arguments": {}}, req_id=3),
                headers=_mcp_headers(raw_pat),
            )
            assert r_cases.status_code == 200
            cases_payload = json.loads(r_cases.json()["result"]["content"][0]["text"])
            returned_ids = {c["case_id"] for c in cases_payload["data"]["cases"]}
            assert returned_ids == {allowed_id}
            assert secret_id not in returned_ids

            # 5. Calling a tool on secret_case is denied BEFORE invoking the underlying tool
            r_denied = client.post(
                "/api/mcp",
                json=_rpc(
                    "tools/call",
                    {
                        "name": "get_financial_transactions",
                        "arguments": {"case_id": secret_id, "start_date": "2022-01-01"},
                    },
                    req_id=4,
                ),
                headers=_mcp_headers(raw_pat),
            )
            assert r_denied.status_code == 200
            denied_payload = json.loads(r_denied.json()["result"]["content"][0]["text"])
            assert denied_payload["status"] == "error"
            assert "view access" in denied_payload["error"].lower()
            assert len(captured_calls) == 0

            # 6. Calling get_financial_transactions on allowed_case succeeds, adds readable amounts, strips internal fields
            r_ok = client.post(
                "/api/mcp",
                json=_rpc(
                    "tools/call",
                    {
                        "name": "get_financial_transactions",
                        "arguments": {
                            "case_id": allowed_id,
                            "start_date": "2022-01-01",
                            "end_date": "2022-12-31",
                        },
                    },
                    req_id=5,
                ),
                headers=_mcp_headers(raw_pat),
            )
            assert r_ok.status_code == 200
            ok_payload = json.loads(r_ok.json()["result"]["content"][0]["text"])
            assert ok_payload["status"] == "success"
            assert "result_id" not in ok_payload
            assert "artifact" not in ok_payload
            txn = ok_payload["data"]["transactions"][0]
            assert txn["amount_minor"] == "146353683"
            assert txn["amount"] == "MXN 1,463,536.83"
            assert ok_payload["data"]["totals"]["debits"] == "MXN 1,463,536.83"
            assert captured_calls[0][0] == allowed_id
    finally:
        mcp_bridge.set_session_factory_override(None)
