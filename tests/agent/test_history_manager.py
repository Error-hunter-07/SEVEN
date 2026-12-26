def test_history_trimming_keeps_complete_user_turns(monkeypatch):
    from LLMEngine import history_manager

    monkeypatch.setattr(history_manager, "MAX_HISTORY_TURNS", 1)
    monkeypatch.setattr(history_manager, "messages", [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "old"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "old-call"}]},
        {"role": "tool", "tool_call_id": "old-call", "content": "old result"},
        {"role": "assistant", "content": "old answer"},
        {"role": "user", "content": "latest"},
        {"role": "assistant", "content": "latest answer"},
    ])

    assert history_manager.get_trimmed_history() == [
        {"role": "system", "content": "system"},
        {"role": "user", "content": "latest"},
        {"role": "assistant", "content": "latest answer"},
    ]
