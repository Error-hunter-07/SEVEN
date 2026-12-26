def test_mixed_tool_calls_execute_once(monkeypatch):
    from ToolCalling import tool_executor as executor

    calls = []
    monkeypatch.setattr(executor, "_run_call",
                        lambda call: calls.append(call) or "result")
    # CHANGED: JSON key order differs across formats; the action is identical.
    tagged = '<tool_call>{"tool":"save","arguments":{"b":2,"a":1}}</tool_call>'
    native = [{"id": "n1", "function": {"name": "save", "arguments": '{"a":1,"b":2}'}}]
    result = executor.execute_tool_calls(tagged, native)
    assert len(calls) == 1
    assert result == {"n1": "result", "tag-0": "result"}


def test_invalid_native_does_not_block_valid_tag(monkeypatch):
    from ToolCalling import tool_executor as executor

    calls = []
    monkeypatch.setattr(executor, "_run_call",
                        lambda call: calls.append(call) or "result")
    result = executor.execute_tool_calls(
        '<tool_call>{"tool":"save","arguments":{"a":1}}</tool_call>',
        [{"id": "n", "function": {"name": "save", "arguments": "{"}}])
    assert len(calls) == 2  # Invalid native is reported; valid tag remains usable.
    assert calls[0]["invalid_arguments"]
    assert result["tag-0"] == "result"
