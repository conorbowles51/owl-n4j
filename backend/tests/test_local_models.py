"""An installation that runs its own models (services/local_models.py): every role answered on the machine, a prompt
that does not fit refused instead of cut, vectors of two models never mixed, and nothing changed where it is off."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from services import local_models

BACKEND = Path(__file__).resolve().parents[1]
DEPLOY = BACKEND.parent / "deploy" / "local"


class FakeOllama(BaseHTTPRequestHandler):
    """Answers as Ollama 0.40 does, with what the test put in ``server.answers``."""

    def log_message(self, *args):
        pass

    def _send(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self._send(200, {"models": [{"name": "small:4b", "digest": "abc123"}, {"name": "bge-m3:latest", "digest": "e5"}]})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/inference":
            self.server.seen.append((self.path, raw))
            return self._send(200, {"text": " Hello there.", "language": "en", "segments": [
                {"id": 0, "start": 0.0, "end": 1.5, "text": " Hello there."}, {"id": 1, "start": 1.5, "end": 2, "text": " "}]})
        body = json.loads(raw)
        self.server.seen.append((self.path, body))
        if self.path == "/api/embed":
            return self._send(200, {"embeddings": [[0.1, 0.2, 0.3]] * len(body["input"]), "prompt_eval_count": 4})
        status, answer = self.server.answers.pop(0) if self.server.answers else (200, {})
        self._send(status, answer or {"message": {"content": "yes"}, "done_reason": "stop", "prompt_eval_count": 12,
                                      "eval_count": 2})


@pytest.fixture
def ollama(tmp_path, monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    server.seen, server.answers = [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    path = tmp_path / "models.json"
    path.write_text(json.dumps({
        "profile": "test", "seed": 7, "timeout_seconds": 20,
        "models": [{"id": "small:4b", "name": "Small", "url": url, "context": 4096, "output": 512, "tools": True,
                    "thinking": True},
                   {"id": "eyes:3b", "name": "Eyes", "url": url, "context": 4096, "images": True}],
        "roles": {"text": "small:4b", "careful": "small:4b", "agent": "small:4b", "vision": "eyes:3b"},
        "embedding": {"model": "bge-m3", "url": url, "dimension": 3, "context": 8192},
        "speech": {"url": url, "model": "ggml-small"}}))
    monkeypatch.setenv("LOUPE_LOCAL_MODELS_FILE", str(path))
    local_models.reset()
    server.path = path
    yield server
    server.shutdown()
    server.server_close()
    local_models.reset()


def child(ollama, code):
    """Run ``code`` in a new process of a local installation: the switch is read when the modules load."""
    env = {**os.environ, "LOUPE_LOCAL_MODELS_FILE": str(ollama.path), "PYTHONPATH": str(BACKEND),
           "OPENAI_API_KEY": "sk-should-never-be-used", "DEEPSEEK_API_KEY": "sk-should-never-be-used"}
    done = subprocess.run([sys.executable, "-c", code], env=env, cwd=BACKEND, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_off_unless_the_file_is_named(monkeypatch):
    monkeypatch.delenv("LOUPE_LOCAL_MODELS_FILE", raising=False)
    assert not local_models.enabled()
    assert local_models.embedding_space() == {"model": "text-embedding-3-small", "dimension": 1536}


def test_every_request_is_repeatable_and_never_cut(ollama):
    answer = local_models.chat("small:4b", [{"role": "user", "content": "q"}], max_output_tokens=9000)
    path, body = ollama.seen[0]
    assert path == "/api/chat"
    assert body["options"] == {"temperature": 0, "seed": 7, "num_ctx": 4096, "num_predict": 512}
    assert body["truncate"] is False and body["shift"] is False and body["think"] is False
    assert answer["text"] == "yes" and answer["usage"]["total_tokens"] == 14


@pytest.mark.parametrize("reply", [
    (400, {"error": "the input length exceeds the context length"}),
    (200, {"message": {"content": "an answer from half the text"}, "done_reason": "stop", "prompt_eval_count": 4096}),
])
def test_a_prompt_that_does_not_fit_is_refused(ollama, reply):
    ollama.answers.append(reply)
    with pytest.raises(local_models.PromptTooLong):
        local_models.chat("small:4b", [{"role": "user", "content": "long"}])


def test_a_missing_model_and_a_stopped_server_say_so(ollama):
    ollama.answers += [(404, {"error": "model not found"}), (503, {"error": "busy"})]
    with pytest.raises(local_models.LocalModelError, match="not installed"):
        local_models.chat("small:4b", [{"role": "user", "content": "q"}])
    with pytest.raises(local_models.LocalModelUnavailable):
        local_models.chat("small:4b", [{"role": "user", "content": "q"}])


def test_images_go_as_images(ollama):
    sent = local_models.to_ollama_messages([{"role": "user", "content": [
        {"type": "text", "text": "read"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJD"}}]}])
    assert sent == [{"role": "user", "content": "read", "images": ["QUJD"]}]
    kept = local_models.to_ollama_messages([local_models.image_message("read", [b"ABC"], ["Page 1"])])
    assert kept[0]["images"] == ["QUJD"] and "1. Page 1" in kept[0]["content"]


def test_vectors_have_the_stated_size(ollama):
    vectors, usage = local_models.embed(["a", "b"])
    assert len(vectors) == 2 and usage["prompt_tokens"] == 4
    local_models.config()["embedding"]["dimension"] = 5
    with pytest.raises(local_models.EmbeddingModelMismatch):
        local_models.embed(["a"])


class Client:
    def __init__(self, existing=None):
        self.existing = existing

    def get_or_create_collection(self, name, metadata=None):
        return SimpleNamespace(name=name, metadata=self.existing if self.existing is not None else metadata)


def test_a_collection_of_another_model_is_refused(ollama):
    assert local_models.open_collection(Client(), "chunks").metadata["embedding_model"] == "bge-m3"
    # made before the model was recorded: OpenAI's vectors
    with pytest.raises(local_models.EmbeddingModelMismatch, match="text-embedding-3-small"):
        local_models.open_collection(Client(existing={"description": "x"}), "chunks")


def test_the_live_sites_collections_still_open(monkeypatch):
    monkeypatch.delenv("LOUPE_LOCAL_MODELS_FILE", raising=False)
    local_models.open_collection(Client(existing={"description": "x"}), "chunks")
    with pytest.raises(local_models.EmbeddingModelMismatch):
        local_models.open_collection(Client(existing={"embedding_model": "bge-m3", "embedding_dimension": 1024}), "chunks")


def test_every_collection_is_opened_through_the_check():
    """A collection opened any other way is made without its model and refused ever after, or searched unchecked."""
    roots = [BACKEND / "services", BACKEND / "routers", BACKEND.parent / "evidence-engine" / "app"]
    loose = [str(path) for root in roots for path in root.rglob("*.py")
             if ".get_or_create_collection(name" in path.read_text(encoding="utf-8") and path.name != "local_models.py"]
    assert loose == []


def test_background_work_waits_for_a_model_server_that_is_away(ollama):
    pauses = local_models.waits_for_server()
    assert sum(pauses) == 1800 and pauses[:3] == [2, 4, 8] and max(pauses) == 60
    assert local_models.waits_for_server(0) == []


def test_speech_is_told_from_music_before_it_is_written_down(ollama):
    fields = local_models.speech_request()[1]
    assert fields["vad"] == "true" and fields["vad_threshold"] == "0.35" and fields["temperature_inc"] == "0.2"


def test_speech_gives_words_and_times_and_no_speaker(ollama):
    heard = local_models.speech_result({"text": " Hello.", "segments": [{"offsets": {"from": 0, "to": 1500}, "text": " Hello."}]})
    assert heard["segments"] == [{"id": "0", "start": 0.0, "end": 1.5, "text": "Hello."}]


def test_a_transcript_without_speakers_says_so():
    from services.transcript_review import render_revision
    source = SimpleNamespace(text="Hello.", segments=[
        {"id": "a", "start": 0, "end": 1, "text": "Hello.", "speaker": local_models.NO_SPEAKER},
        {"id": "b", "start": 1, "end": 2, "text": "Bye.", "speaker": "A"}])
    payload = {"text_overrides": {}, "turn_speaker_overrides": {}, "speakers": {}, "speaker_merges": {},
               "speaker_entity_ids": {}}
    names = [t["speaker_name"] for t in render_revision(source, SimpleNamespace(
        payload=payload, id="r", digest="d"))["metadata"]["transcript_turns"]]
    assert names == ["Speaker not identified", "Speaker 1"]


@pytest.mark.parametrize("profile", ["cpu", "rocm"])
def test_the_shipped_files_are_usable(profile):
    path = DEPLOY / f"models.{profile}.json"
    found = json.loads(path.read_text())
    local_models._check(found, str(path))
    assert found["profile"] == profile


def test_a_local_installation_offers_and_uses_only_its_own_models(ollama):
    seen = child(ollama, """
import json, config
from models.llm_models import AVAILABLE_MODELS, active_providers
from services import ai_model_policy as policy, ai_provider_credentials as keys
from services.financial import vision_reader as vr
from services.llm_service import llm_service
for workload, entry in policy.DEFAULT_POLICY.items():
    policy._validated_entry(workload, entry, None)
stored = policy._normalized_configuration({w: {"provider": "openai", "model_id": "gpt-5.6-terra"} for w in policy.WORKLOADS})
print(json.dumps({
 "providers": sorted({m.provider.value for m in AVAILABLE_MODELS}), "active": [p.value for p in active_providers()],
 "policy": sorted({e["provider"] for e in policy.DEFAULT_POLICY.values()}), "workloads": sorted(policy.DEFAULT_POLICY) == sorted(policy.WORKLOADS),
 "stored": sorted({e["provider"] for e in stored.values()}), "chain": stored["financial_vision"],
 "keys": list(keys.SUPPORTED_PROVIDERS), "embedding": [config.EMBEDDING_PROVIDER, config.EMBEDDING_MODEL],
 "price": vr.price("small:4b"), "approved": vr.approved("x"), "default": llm_service.get_current_config()}))
""")
    assert seen["providers"] == seen["active"] == seen["policy"] == seen["stored"] == seen["keys"] == ["ollama"]
    assert seen["workloads"]
    assert seen["chain"]["deepseek_only"] is False and len(seen["chain"]["chain"]) == 1
    assert seen["embedding"] == ["ollama", "bge-m3"]
    assert seen["price"] == [0, 0] and seen["approved"] is True and seen["default"] == ["ollama", "small:4b"]


def test_the_backends_calls_go_to_this_machine(ollama):
    ollama.answers += [
        (200, None),
        (200, {"message": {"content": '{"a": 1}'}, "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 1}),
        (200, {"message": {"content": "cut"}, "done_reason": "length", "prompt_eval_count": 5, "eval_count": 1}),
        (200, {"message": {"content": "", "tool_calls": [{"function": {"name": "find", "arguments": {"q": "x"}}}]},
               "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 1})]
    seen = child(ollama, """
import json
from services.llm_service import IncompleteAnswer, LLMExecutionContext
from services.embedding_service import embedding_service
from services.agent.graph import AgentGraphRunner
from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
text = LLMExecutionContext("ollama", "small:4b", api_key="local"); text.caller_records_cost = True
eyes = LLMExecutionContext("ollama", "eyes:3b", api_key="local")
out = {"text": text.call("q"), "usage": text.last_usage}
out["vision"] = eyes.call_vision_json("read", [b"png"], schema={"type": "object"}, schema_name="s")
try:
    text.call("q")
except IncompleteAnswer as exc:
    out["cut"] = str(exc)
@tool
def find(q: str) -> str:
    "Find."
    return q
answer = AgentGraphRunner(provider="ollama", model_id="small:4b").base_model.bind_tools([find]).invoke([HumanMessage(content="q")])
out["call"] = [answer.tool_calls[0]["name"], answer.tool_calls[0]["args"]]
out["vector"] = embedding_service.generate_embedding("a")
print(json.dumps(out))
""")
    assert seen["text"] == "yes" and seen["usage"]["prompt_tokens"] == 12
    assert json.loads(seen["vision"]) == {"a": 1}
    assert "stopped before finishing" in seen["cut"]
    assert seen["call"] == ["find", {"q": "x"}]
    assert seen["vector"] == [0.1, 0.2, 0.3]
    assert {path for path, _ in ollama.seen} == {"/api/chat", "/api/embed"}


def test_thinking_is_never_part_of_the_answer(ollama, monkeypatch):
    payload = {"model": "m", "options": {"num_ctx": 1000}}
    found = local_models.chat_result({"message": {"content": "hm, so\n</think>\n\nYes."}, "prompt_eval_count": 5,
                                      "eval_count": 9}, payload)
    assert found["text"] == "Yes."
    entry = local_models.config()["models"][0]
    usual = local_models.chat_request(entry["id"], [{"role": "user", "content": "x"}])[1]
    monkeypatch.setitem(entry, "thinking", "always")
    always = local_models.chat_request(entry["id"], [{"role": "user", "content": "x"}])[1]
    assert always["think"] is True
    assert always["options"]["num_predict"] == usual["options"]["num_predict"] + 2048


def test_the_number_of_threads_is_asked_for_only_where_it_is_set(ollama, monkeypatch):
    found = local_models.config()
    entry = found["models"][0]
    ask = lambda: local_models.chat_request(entry["id"], [{"role": "user", "content": "x"}])[1]["options"]
    assert "num_thread" not in ask()
    local_models.embed(["a"])
    assert "num_thread" not in ollama.seen[-1][1]["options"]
    monkeypatch.setitem(entry, "threads", 1)
    monkeypatch.setitem(found["embedding"], "threads", 2)
    assert ask()["num_thread"] == 1
    local_models.embed(["a"])
    assert ollama.seen[-1][1]["options"]["num_thread"] == 2


def test_a_text_too_long_to_embed_is_refused_in_words(ollama):
    """Real Ollama answers 400 with this text; the first version looked the embedding model up as a chat model."""
    name = local_models.config()["embedding"]["model"]
    with pytest.raises(local_models.PromptTooLong, match=name):
        local_models.refuse_status(400, '{"error":"the input length exceeds the context length"}', name)


def test_a_model_partly_outside_the_graphics_card_is_said():
    from services.local_check import on_card
    whole = on_card("big:30b", {"size": 26_000_000_000, "size_vram": 26_000_000_000, "context_length": 131072})
    part = on_card("big:30b", {"size": 40_000_000_000, "size_vram": 30_000_000_000})
    assert whole[0] and "window 131072" in whole[1]
    assert not part[0] and "only 75%" in part[1] and "smaller" in part[1]
    assert not on_card("big:30b", None)[0]
