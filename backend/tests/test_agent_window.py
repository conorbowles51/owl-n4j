"""The agent on a model that runs on this machine: tools, instructions and results that fit the model's window."""
import json
from types import SimpleNamespace

import pytest

from services import local_models
from services.agent import graph, local_chat, window
from services.agent.model_payloads import message_budget_chars, run_budget_chars


def made(sizes):
    tools = [SimpleNamespace(name=name) for name in sizes]
    return tools, [{"type": "function", "function": {"name": n, "description": "x" * s}} for n, s in sizes.items()]


def test_a_cloud_model_is_given_every_tool_and_the_full_instructions(monkeypatch):
    monkeypatch.setattr(local_models, "enabled", lambda: False)
    tools, definitions = made({"a": 900_000, "b": 10})
    assert window.window_of("gpt-5.6-sol") is None
    assert window.offered(tools, definitions, None) is definitions
    full = graph.render_system_prompt(case_id="c", significant=False, mandate_context_block="", artifact_preference="auto",
                                      available_artifact_context="")
    assert len(full) > 25_000


def test_a_small_window_is_given_the_tools_most_questions_need():
    tools, definitions = made({"propose_claim": 2000, "create_artifact": 3000, "search_case": 2000, "get_document_text": 1500})
    kept = [d["function"]["name"] for d in window.offered(tools, definitions, 4096)]
    assert kept == ["search_case", "get_document_text"]
    assert len(window.offered(tools, definitions, 131_072)) == 4


def test_every_tool_named_first_exists():
    from services.agent.tools import AgentToolContext, make_agent_tools
    names = {tool.name for tool in make_agent_tools(AgentToolContext(case_id="c"))}
    assert set(window.FIRST) <= names and {tool for _, tool in window.KINDS} <= names


def test_the_tools_and_instructions_of_the_shipped_files_leave_room(monkeypatch):
    from pathlib import Path
    from services.agent.lean_history import tool_definitions
    from services.agent.tools import AgentToolContext, make_agent_tools
    tools = make_agent_tools(AgentToolContext(case_id="c"))
    definitions = tool_definitions(tools)
    for file in sorted((Path(__file__).parents[2] / "deploy/local").glob("models.*.json")):
        found = json.loads(file.read_text())
        entry = next(m for m in found["models"] if m["id"] == found["roles"]["agent"])
        monkeypatch.setattr(local_models, "enabled", lambda: True)
        monkeypatch.setattr(local_models, "model", lambda *_a, entry=entry, **_k: entry)
        kept = window.offered(tools, definitions, window.window_of(entry["id"]))
        prompt = graph.render_system_prompt(case_id="c", significant=False, mandate_context_block="",
                                            artifact_preference="auto", available_artifact_context="", model_id=entry["id"])
        used = (len(json.dumps(kept)) + len(prompt)) / 4
        assert used < 0.4 * entry["context"], file.name
        if entry["context"] >= 131_072:
            assert len(kept) == len(tools), file.name


def test_older_results_are_shortened_and_say_so_and_the_latest_is_whole():
    wire = [{"role": "system", "content": "rules"}, {"role": "user", "content": "who?"},
            {"role": "tool", "tool_name": "a", "content": "1" * 5000}, {"role": "tool", "tool_name": "b", "content": "2" * 5000}]
    out = local_chat.fitted(wire, 8000)
    assert out[3] == wire[3] and out[:2] == wire[:2]
    assert "of 5000 characters" in out[2]["content"] and len(json.dumps([out, []])) <= 8000
    assert local_chat.fitted(wire, 20_000) is wire


def test_a_results_share_is_unchanged_for_a_cloud_window_and_small_for_a_small_one():
    cloud = run_budget_chars(128_000)
    assert message_budget_chars(cloud, cloud) == 12_000
    small = run_budget_chars(16_384)
    assert message_budget_chars(small, small) < 8_000


def test_with_no_model_named_the_window_is_the_agent_roles_model(monkeypatch):
    # run_record asks window_of(None) for every run; it called a function local_models does not have, the
    # AttributeError escaped, and every agent run on a local model lost its new conversation (24 Dec)
    found = {"models": [{"id": "m-agent", "context": 32768}, {"id": "m-other", "context": 4096}],
             "roles": {"agent": "m-agent", "chat": "m-other"}}
    monkeypatch.setattr(local_models, "enabled", lambda: True)
    monkeypatch.setattr(local_models, "config", lambda: found)
    assert window.window_of(None) == 32768
    assert window.window_of("m-other") == 4096
