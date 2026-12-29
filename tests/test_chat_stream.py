"""Exercise real SSE framing without starting a model or changing session data."""
import json
import pytest

from LLMEngine.chat_stream import collect


class Stream:
    headers = {}

    def __init__(self, *parts, finish="stop"):
        self.parts = parts
        self.finish = finish

    def iter_lines(self, **kwargs):
        yield b": ping"
        for delta in self.parts:
            yield b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode()
        if self.finish:
            yield b'data: {"choices":[{"finish_reason":"' + self.finish.encode() + b'"}]}'
        yield b'data: {"choices":[],"usage":{"total_tokens":42}}'
        yield b"data: [DONE]"


def test_preview_and_usage():
    seen = []
    result = collect(Stream({"reasoning_content": "private"}, {"content": "नमस्ते"},
                            {"content": " Seven"}), seen.append)
    assert seen[0] == "नमस्ते"
    assert result["choices"][0]["message"]["content"] == "नमस्ते Seven"
    assert result["usage"]["total_tokens"] == 42


def test_split_calls_are_reassembled_privately():
    seen = []
    parts = [{"index": 0, "id": "c", "function": {"name": "search", "arguments": "{"}},
             {"index": 0, "function": {"arguments": "}"}}]
    result = collect(Stream(*({"tool_calls": [p]} for p in parts), finish="tool_calls"), seen.append)
    assert seen == []
    call, = result["choices"][0]["message"]["tool_calls"]
    assert call["function"] == {"name": "search", "arguments": "{}"}


def test_control_tags_and_interruption():
    seen = []
    collect(Stream({"content": "<"}, {"content": "|tool_call|>secret"}), seen.append)
    assert seen == []
    with pytest.raises(ValueError):
        collect(Stream({"content": "unfinished"}, finish=None), seen.append)


def test_inline_reasoning_and_code():
    # Keep streaming after both a hidden block and an ordinary comparison.
    seen = []
    result = collect(Stream({"content": "<thi"}, {"content": "nk>private"},
                            {"content": "</think>if a < b:"}), seen.append)
    assert seen == ["if a < b:"]
    assert result["choices"][0]["message"]["content"] == seen[0]
