"""The API under a licence that is not valid (services.licence_lock); the check points themselves: licence/tests."""
import ast
from pathlib import Path

import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient

from loupe_licence import LicenceLocked
from services import licence_lock

BACKEND = Path(__file__).resolve().parents[1]
CASE = "cded78d0-e659-44cc-940d-d8f8c8012760"


def refuse(code):
    def require():
        raise LicenceLocked(code)
    return require


@pytest.fixture
def api():
    app = FastAPI()
    licence_lock.install(app)
    for path in ("/api/health", "/api/cases", f"/api/cases/{CASE}/exports", "/api/search", "/api/auth/me"):
        app.get(path)(lambda: {"ok": True})

    @app.get("/api/inner")
    def inner():
        raise LicenceLocked("feature")

    @app.websocket("/api/ws")
    async def ws(socket: WebSocket):
        await socket.accept()
        await socket.send_text("open")
    return TestClient(app)


def test_open_in_the_repo_build(api):
    assert api.get("/api/search").json() == {"ok": True}
    assert api.get("/api/licence/status").json() == {"enforced": False, "locked": False}


def test_locked_answers_423_with_the_reason(api, monkeypatch):
    monkeypatch.setattr(licence_lock.licence_api, "require", refuse("licence_expired"))
    monkeypatch.setattr(licence_lock.licence_exports, "require", refuse("licence_expired"))
    for path in ("/api/search", "/api/cases", "/api/auth/me", "/api/nothing"):
        answer = api.get(path)
        assert answer.status_code == 423
        assert answer.json() == {"detail": LicenceLocked("licence_expired").message, "licence": "licence_expired"}
    assert api.get("/api/health").status_code == 200
    assert api.get("/api/licence/status").status_code == 200
    with pytest.raises(Exception), api.websocket_connect("/api/ws") as socket:
        socket.receive_text()


def test_export_switch_opens_only_the_export_paths(api, monkeypatch):
    monkeypatch.setattr(licence_lock.licence_api, "require", refuse("licence_expired"))
    for path, status in ((f"/api/cases/{CASE}/exports", 200), ("/api/cases", 200), ("/api/auth/me", 200),
                         ("/api/search", 423), ("/api/cases/../search", 423)):
        assert api.get(path).status_code == status, path


def test_a_lock_found_inside_a_service_is_also_423(api):
    assert api.get("/api/inner").status_code == 423


@pytest.mark.parametrize("path,point,functions", [
    ("services/evidence_engine_client.py", "processing", ["_get_client"]),
    ("services/llm_service.py", "models", ["call", "call_vision_json"]),
    ("services/embedding_service.py", "models", ["generate_embedding", "generate_embeddings_batch"]),
    ("services/case_search/service.py", "search", ["ranked", "search"]),
    ("services/search/search.py", "search", ["_group", "freeze_group"]),
    ("services/meaning_search.py", "search", ["word_search_documents", "exact_words_documents"]),
    ("services/vector_db_service.py", "search", ["search_entities", "search_chunks"]),
    ("services/agent/graph.py", "agent", ["invoke_model", "_free_call_refusal"]),
    ("services/agent/durable_execution.py", "agent", ["stream"]),
    ("services/agent/export_documents.py", "exports", ["document_html", "document_docx"]),
    ("services/client_report.py", "exports", ["render_html", "render_pdf", "render_docx"]),
    ("services/financial_export_service.py", "exports", ["build_financial_export_html", "generate_financial_pdf"]),
    ("services/caseport/jobs.py", "exports", ["run_one"]),
    ("../evidence-engine/app/services/openai_client.py", "worker", ["chat_completion", "embed_texts", "transcribe_audio"]),
])
def test_every_core_service_calls_its_check_point(path, point, functions):
    tree = ast.parse((BACKEND / path).read_text())
    for name in functions:
        bodies = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
        assert any(isinstance(s, ast.Expr) and ast.unparse(s) == f"licence_{point}.require()"
                   for b in bodies for s in b.body), f"{path}: {name}"


def test_every_engine_job_is_licensed():
    tree = ast.parse((BACKEND / "../evidence-engine/app/worker.py").read_text())
    jobs = [n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.args.args and n.args.args[0].arg == "ctx"]
    assert len(jobs) >= 6
    assert [j.name for j in jobs if "licensed" not in [ast.unparse(d) for d in j.decorator_list]] == []
