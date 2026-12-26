"""Repeated tool requests must stop before another dispatch."""


def test_repeated_calls_stop_at_budget():
    from LLMEngine.agent_loop import run_agent_loop
    calls = []
    def complete(*args, **kwargs):
        return {"text": '<tool_call>{"tool":"demo","arguments":{}}</tool_call>'}
    def execute(**kwargs):
        calls.append(kwargs)
        return {"tag-0": "ok"}
    result = run_agent_loop([{"role": "user", "content": "test"}], complete, execute)
    # Identical requests are bounded across model iterations.
    assert len(calls) == 2
    assert result.status == "partial"
