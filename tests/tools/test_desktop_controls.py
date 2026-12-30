"""Exercise Windows effects against fakes, never the developer's desktop."""
import json
from types import SimpleNamespace
import pytest
from ToolCalling.tool_catalog import registry
from ToolCalling.argument_validator import normalize
from ToolCalling import tool_executor
from ToolCalling.permissions import approver
from Tools import desktop


@pytest.mark.parametrize("name,args", [
    ("open_application", {"app":"cmd.exe"}),
    ("open_url", {"url":"file:///local"}),
    ("open_url", {"url":"https://a@b.com/"}),
    ("open_folder", {"folder":".."}),
    ("set_volume", {"percent":101}),
    ("set_volume", {"percent":True}),
    ("control_media", {"action":"delete"}),
    ("show_notification", {"text":"x"*513}),
    ("write_clipboard", {"text":"\x00"}),
])
def test_rejected_targets(name, args):
    with pytest.raises(ValueError):
        normalize(registry.get_tool(name),args)


def test_volume_requires_approval_and_respects_selection(monkeypatch):
    tool = registry.get_tool("set_volume")
    monkeypatch.setattr(tool, "enabled", True)
    volume = []
    monkeypatch.setattr(desktop, "endpoint", lambda: SimpleNamespace(
        SetMasterVolumeLevelScalar=lambda value,_: volume.append(value),
        GetMasterVolumeLevelScalar=lambda: volume[-1]))
    monkeypatch.setattr(tool_executor.tool_execution_service, "execute",
                        lambda turn, call, invoke, policy: invoke(call).encode())
    def run(names):
        results = tool_executor.execute_tool_calls(
            text='<tool_call>{"tool":"set_volume","arguments":{"percent":25}}</tool_call>',
            allowed_tool_names=names, turn_id="t")
        return json.loads(results["tag-0"])
    assert run({tool.name})["error_code"] == "APPROVAL_UNAVAILABLE"
    token = approver.set(lambda r: r.target == '{"percent": 25}')
    try:
        assert run(set())["error_code"] == "DENIED"
        assert run({tool.name})["status"] == "succeeded"
        assert volume == [.25]
    finally:
        approver.reset(token)


def test_browser_dispatch(monkeypatch):
    opened = []
    monkeypatch.setattr(desktop.os, "startfile", opened.append, raising=False)
    url = "https://example.org/"
    desktop.open_url(**normalize(registry.get_tool("open_url"), {"url":url}))
    assert opened == [url]
