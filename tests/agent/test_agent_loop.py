"""Unit tests for bounded plan/execute/inspect task orchestration."""

from LLMEngine.agent_loop import MAX_TOOL_ITERATIONS_PER_TASK, run_agent_loop


def _call(call_id, tool_name):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": tool_name, "arguments": "{}"},
    }


def test_loop_plans_before_tools_then_inspects_results():
    responses = [
        {"text": "", "native_calls": [_call("plan-1", "update_scratchpad_state")]},
        {"text": "", "native_calls": [_call("search-1", "search_semantic_memory")]},
        {"text": "The stored preference is blue.", "native_calls": []},
    ]
    completion_calls = []
    execution_calls = []

    def complete(messages, use_tools=True, allowed_tool_names=None):
        completion_calls.append((messages, use_tools, allowed_tool_names))
        if len(completion_calls) == 2:
            assert any(m.get("role") == "tool" and m.get("tool_call_id") == "plan-1" for m in messages)
            assert any("Compare them with the scratchpad plan" in (m.get("content") or "") for m in messages)
        return responses.pop(0)

    def execute_tools(text, native_tool_calls, allowed_tool_names=None):
        execution_calls.append((native_tool_calls, allowed_tool_names))
        return {call["id"]: f"result for {call['id']}" for call in native_tool_calls}

    result = run_agent_loop(
        [{"role": "user", "content": "Find my favorite color"}],
        complete,
        execute_tools,
    )

    assert completion_calls[0][2] == frozenset({"update_scratchpad_state"})
    assert execution_calls[0][1] == frozenset({"update_scratchpad_state"})
    assert execution_calls[1][1] is None
    assert result.final_text == "The stored preference is blue."
    assert result.tool_iterations == 2
    assert [message["role"] for message in result.history_messages] == [
        "assistant", "tool", "assistant", "tool", "assistant"
    ]


def test_loop_never_exceeds_five_iterations_and_final_call_has_no_tools():
    tool_iterations = 0
    final_call = []

    def complete(messages, use_tools=True, allowed_tool_names=None):
        nonlocal tool_iterations
        if not use_tools:
            final_call.append((messages, use_tools))
            return {"text": "I verified some progress; the full task remains unresolved.", "native_calls": []}
        tool_iterations += 1
        tool_name = "update_scratchpad_state" if tool_iterations == 1 else "search_semantic_memory"
        call = _call(f"call-{tool_iterations}", tool_name)
        call["function"]["arguments"] = {"query": f"topic {tool_iterations}"}
        return {"text": "", "native_calls": [call]}

    def execute_tools(text, native_tool_calls, allowed_tool_names=None):
        return {native_tool_calls[0]["id"]: "evidence"}

    result = run_agent_loop(
        [{"role": "user", "content": "Do a multi-step task"}],
        complete,
        execute_tools,
    )

    assert tool_iterations == MAX_TOOL_ITERATIONS_PER_TASK
    assert result.tool_iterations == MAX_TOOL_ITERATIONS_PER_TASK
    assert result.iteration_limit_reached is True
    assert final_call and final_call[0][1] is False


def test_scratchpad_records_task_iteration_and_verified_result_summaries(monkeypatch):
    import tiktoken

    class FakeEncoding:
        def encode(self, text):
            return text.split()

    # The scratchpad summarizer imports token_counter; avoid a network fetch
    # for tiktoken's encoding data in this isolated state test.
    monkeypatch.setattr(tiktoken, "get_encoding", lambda _name: FakeEncoding())
    from MemoryManagement.shortterm_memory.scratchpad import Scratchpad

    scratchpad = Scratchpad()
    scratchpad.begin_task("Complete the task")
    scratchpad.record_agent_progress(
        iteration=3,
        status="reviewing",
        action="Inspect search results",
        tool_names=("search_semantic_memory",),
        results=("result-id: matched preference",),
    )

    assert scratchpad.state["planning"]["current_goal"] == "Complete the task"
    assert scratchpad.state["execution"]["agent_iteration"] == 3
    assert scratchpad.state["execution"]["task_status"] == "reviewing"
    assert scratchpad.state["tool_outputs"]["agent_loop"]["results"] == [
        "result-id: matched preference"
    ]
    scratchpad.record_agent_progress(iteration=3, status="complete", action="Task finished")
    trace = scratchpad.state["tool_outputs"]["agent_loop"]["events"]
    assert len(trace) == 2
    assert trace[0]["results"] == ["result-id: matched preference"]

