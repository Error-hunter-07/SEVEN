"""A live, bidirectional desktop turn must receive approval without deadlock."""
from contextlib import contextmanager
import json
from queue import Queue
from types import SimpleNamespace

import pytest
from Runtime.desktop import serve
from ToolCalling import tool_executor
from ToolCalling.tool_definition import Tool


@pytest.mark.parametrize("decision", ["once", "deny"])
def test_turn_waiting_for_permission(monkeypatch, decision):
    source = Queue()
    source.put('{"kind":"chat","text":"clipboard"}')
    called = []
    messages = []
    tool = Tool("fake_read", "", {}, lambda: called.append(True) or "ok",
                domain="desktop", capability="clipboard.read")
    monkeypatch.setitem(tool_executor.registry.tools, tool.name, tool)

    class Output:
        def write(self, line):
            if not line.startswith("{"):
                return
            response = json.loads(line)
            messages.append(response)
            if response["kind"] == "approval":
                assert "history" in response["target"]
                source.put(json.dumps(dict(kind="approval", id=response["id"], decision=decision)))
                source.put(None)

        def flush(self):
            pass

    def ask(text, progress_callback):
        output = tool_executor.execute_tool_calls(turn_id="turn", native_tool_calls=[
            {"id":"c", "function":{"name":tool.name, "arguments":"{}"}}])
        return SimpleNamespace(text=output["c"], status="completed", actions=(), warnings=(),
                               persistence_status="saved", turn_id="turn")

    @contextmanager
    def app(**kwargs):
        yield SimpleNamespace(ask_result=ask)

    serve(app, iter(lambda: source.get(timeout=3), None), Output())
    assert [x["kind"] for x in messages] == ["approval", "approval_closed", "reply"]
    assert bool(called) == (decision == "once")

@pytest.mark.parametrize("decision", ["once", "deny", "timeout"])
def test_actual_volume_turn(monkeypatch, tmp_path, decision):
    # Reproduce the reported command with real policy, turn journal and IPC,
    # replacing only the hardware, stored grants and background extraction.
    from uuid import uuid4
    from unittest.mock import Mock
    from LLMEngine import agent_turn_service as agent
    from ToolCalling.approval import Grants
    from Tools import desktop
    from Runtime.approval_channel import Commands

    monkeypatch.setattr(agent.extraction_worker, "queue_turn", lambda *args: None)
    monkeypatch.setattr(tool_executor.registry.get_tool("set_volume"), "enabled", True)
    monkeypatch.setattr("ToolCalling.approval.Grants", lambda: Grants(tmp_path / "grants"))
    written = []
    monkeypatch.setattr(desktop, "endpoint", lambda: SimpleNamespace(
        SetMasterVolumeLevelScalar=lambda value, _: written.append(value),
        GetMasterVolumeLevelScalar=lambda: written[-1]))
    service = agent.AgentTurnService(uuid4().hex, complete=Mock(side_effect=[
        {"text": '{"goal":"set volume"}'},
        {"text": '{"capabilities":["set volume"]}'},
        {"text": "Volume set to 50%."},
    ]))
    source = Queue()
    source.put(json.dumps({"kind":"chat", "text":"set system volume to 50%"}))
    messages = []

    @contextmanager
    def app(**kwargs):
        yield service

    class Output:
        def write(self, line):
            if not line.startswith("{"):
                return
            event = json.loads(line)
            messages.append(event)
            if event["kind"] == "approval":
                source.put(json.dumps(dict(kind="approval", id=event["id"], decision=decision)))
                source.put(None)

        def flush(self):
            pass

    if decision == "timeout":
        monkeypatch.setattr(Commands, "_wait", lambda *_: "timeout")
    serve(app, iter(lambda: source.get(timeout=3), None), Output())
    assert any(e["kind"] == "approval" and "50%" in e["target"] for e in messages)
    assert messages[-1]["kind"] == "reply"
    assert written == ([.5] if decision == "once" else [])
    expected = {"timeout":"expired", "deny":"declined", "once":"50%"}
    assert expected[decision] in messages[-1]["text"]
    assert service.complete.call_count == (3 if decision == "once" else 2)


def test_live_news_does_not_loop_through_scratchpad(monkeypatch):
    from uuid import uuid4
    from unittest.mock import Mock
    from LLMEngine import agent_turn_service as agent

    # An absent provider is a capability limit, not a permission refusal.
    monkeypatch.setattr(agent.extraction_worker, "queue_turn", lambda *args: None)
    service = agent.AgentTurnService(uuid4().hex, complete=Mock(side_effect=AssertionError))
    result = service.ask_result("okay, tell me some latest news on internet")
    assert "live news source" in result.text
    assert service.complete.call_count == 0
