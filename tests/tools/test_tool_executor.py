from types import SimpleNamespace


def test_tool_type_error_does_not_retry_callable(monkeypatch):
    from ToolCalling import tool_executor as executor
    from ToolCalling.tool_definition import Tool

    calls = []

    def side_effect_then_type_error(value="x"):
        calls.append(value)
        raise TypeError("failure inside tool")

    monkeypatch.setattr(
        executor.registry,
        "get_tool",
        lambda name: Tool("sample", "sample", {"value": "str"}, side_effect_then_type_error),
    )

    result = executor._run_call({"tool": "sample", "arguments": {"value": "once"}})

    assert calls == ["once"]
    assert "failed" in result.lower()


def test_malformed_native_tool_arguments_are_not_run(monkeypatch):
    from ToolCalling import tool_executor as executor

    calls = []
    monkeypatch.setattr(executor.registry, "get_tool", lambda name: SimpleNamespace(
        parameters={}, func=lambda: calls.append(name)
    ))

    result = executor.execute_tool_calls(native_tool_calls=[{
        "id": "call-1",
        "function": {"name": "sample", "arguments": "{"},
    }])

    assert calls == []
    assert "Invalid JSON" in result["call-1"]
