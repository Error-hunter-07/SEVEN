"""Examples must never be interpreted as executable tool requests."""
from ToolCalling.tool_call_parser import parse_tool_calls


def test_only_standalone_closed_envelopes_execute():
    call = '<tool_call>{"tool":"demo","arguments":{}}</tool_call>'
    # Markdown and malformed closing tags are common in explanatory answers.
    assert parse_tool_calls("```\n" + call + "\n```") == []
    assert parse_tool_calls('<tool_call>{"tool":"demo"}<tool_call>') == []
    assert len(parse_tool_calls(call + "\n" + call)) == 2
