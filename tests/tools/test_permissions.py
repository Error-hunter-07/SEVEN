"""Policy checks must precede side effects in both protocols."""
import json
import pytest
from ToolCalling import tool_executor as ex
from ToolCalling.tool_definition import Tool
from ToolCalling.permissions import approver


def test_registration_and_approval(monkeypatch):
    with pytest.raises(ValueError):
        ex.registry.register(Tool("test", "", {}, lambda: True))
    ran = []
    tool = Tool("sample", "", {}, lambda: ran.append(1) or True,
                domain="desktop", capability="clipboard.read")
    monkeypatch.setitem(ex.registry.tools, tool.name, tool)
    kwargs = dict(text='<tool_call>{"tool":"sample","arguments":{}}</tool_call>',
                  native_tool_calls=[{"id":"a","function":{"name":"sample","arguments":"{}"}}],
                  turn_id="t")
    assert all(json.loads(v)["error_code"] == "APPROVAL_UNAVAILABLE" for v in ex.execute_tool_calls(**kwargs).values())
    assert not ran
    token = approver.set(lambda request: request.name == "sample")
    try:
        ex.execute_tool_calls(**kwargs)
        assert ran == [1]
    finally:
        approver.reset(token)
