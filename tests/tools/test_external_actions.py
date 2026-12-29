"""Interrupted operating system work must not be blindly replayed."""
import json
from ToolCalling import tool_executor, tool_execution_service
from ToolCalling.execution_policies.external import ExternalAction
from ToolCalling.tool_definition import Tool
from ToolCalling.permissions import approver


def test_unknown_recovery_and_redacted_receipt(monkeypatch):
    calls = []
    policy = ExternalAction()
    assert policy.reconcile("key").status == "unknown"
    tool = Tool("test_action", "", {"text": "str"}, lambda text: calls.append(text) or True,
                policy, "desktop", "clipboard.write")
    monkeypatch.setitem(tool_executor.registry.tools, tool.name, tool)
    saved = {}
    def claim(turn, name, arguments):
        assert "private" not in json.dumps(arguments)
        return "key", saved or None
    monkeypatch.setattr(tool_execution_service.executions, "claim_tool_execution", claim)
    monkeypatch.setattr(tool_execution_service, "_record",
                        lambda key, result: saved.update(result=result.encode()))
    token = approver.set(lambda _: True)
    try:
        for _ in range(2):
            result = tool_executor.execute_tool_calls(turn_id="t", native_tool_calls=[
                {"id":"x","function":{"name":"test_action","arguments":{"text":"private"}}}])
            assert json.loads(result["x"])["execution_id"]
        assert calls == ["private"]
    finally:
        approver.reset(token)
