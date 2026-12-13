"""An MCP read that meets the graph driver's one-off buffer error is read once more, not reported as failed."""
import uuid
from contextlib import contextmanager

import services.mcp.bridge as bridge


class _Tool:
    def __init__(self, failures):
        self.name, self.calls, self.failures = "get_case_overview", 0, failures

    def invoke(self, args):
        self.calls += 1
        if self.calls <= self.failures:
            raise BufferError("Existing exports of data: object cannot be re-sized")
        return {"status": "success", "summary": "Case has 3 nodes.", "data": {"total_nodes": 3}}


def _wire(monkeypatch, tool):
    @contextmanager
    def session():
        yield None

    class _User:
        id = uuid.uuid4()

    monkeypatch.setattr(bridge, "open_readonly_session", session)
    monkeypatch.setattr(bridge, "require_case_view", lambda db, case_id, who: (uuid.UUID(case_id), _User()))
    monkeypatch.setattr(bridge, "_build_agent_tools", lambda case_id, user_id, factory: [tool])
    monkeypatch.setattr(bridge, "get_read_session_factory", lambda: None)


def test_one_buffer_error_is_read_again(monkeypatch):
    tool = _Tool(failures=1)
    _wire(monkeypatch, tool)
    out = bridge.invoke_agent_read_tool(str(uuid.uuid4()), "get_case_overview", {}, principal=object())
    assert tool.calls == 2 and out.get("status") != "error" and out["data"]["total_nodes"] == 3


def test_a_second_buffer_error_is_reported(monkeypatch):
    tool = _Tool(failures=2)
    _wire(monkeypatch, tool)
    out = bridge.invoke_agent_read_tool(str(uuid.uuid4()), "get_case_overview", {}, principal=object())
    assert tool.calls == 2 and out["status"] == "error"
