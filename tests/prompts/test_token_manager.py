import json

import pytest

from PromptBuilder.token_manager import prepare_request, SAFETY_MARGIN


def test_memory_space_is_reclaimed_for_agent_results():
    messages = [{"role": "system", "content": "system"},
                {"role": "user", "content": "current query"}]
    memory = "m" * 11000
    chat = prepare_request(messages, [], memory, 1, response_tokens=500,
                           count_tokens=len, context_budget=18000)
    agent_messages = messages + [
        {"role": "assistant", "content": None,
         "tool_calls": [{"id": "call", "function": {"name": "search", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call", "content": "r" * 25000},
    ]
    agent = prepare_request(agent_messages, [], memory, 1, response_tokens=500,
                            count_tokens=len, context_budget=18000)
    assert len(chat[1]["content"]) > len(agent[1]["content"])
    assert agent[1]["content"].endswith("current query")
    assert agent[2]["tool_calls"][0]["id"] == agent[3]["tool_call_id"]
    assert "[truncated]" in agent[3]["content"]
    size = len(json.dumps({"messages": agent, "tools": []}, ensure_ascii=False, separators=(",", ":")))
    assert size + 500 + SAFETY_MARGIN <= 18000
    # The original history remains available for storage and later turns.
    assert len(agent_messages[-1]["content"]) == 25000


def test_history_is_removed_as_complete_turns():
    messages = [{"role": "system", "content": "system"},
                {"role": "user", "content": "old"},
                {"role": "assistant", "content": None, "tool_calls": [{"id": "old"}]},
                {"role": "tool", "tool_call_id": "old", "content": "x" * 8000},
                {"role": "assistant", "content": "answer"},
                {"role": "user", "content": "new"},
                {"role": "assistant", "content": "reply"},
                {"role": "user", "content": "current"}]
    result = prepare_request(messages, [], "", 7, response_tokens=500,
                             count_tokens=len, context_budget=10000)
    assert [m.get("content") for m in result] == ["system", "new", "reply", "current"]


def test_oversized_current_query_is_reported():
    with pytest.raises(ValueError, match="Current query"):
        prepare_request([{"role": "user", "content": "q" * 5000}], [], "", 0,
                        response_tokens=500, count_tokens=len, context_budget=3000)
