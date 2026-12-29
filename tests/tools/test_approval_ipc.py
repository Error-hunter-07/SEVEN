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
    assert [x["kind"] for x in messages] == ["approval", "reply"]
    assert bool(called) == (decision == "once")
