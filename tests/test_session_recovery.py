"""Check recovery after moving it out of session lifecycle coordination."""

from unittest.mock import Mock


def test_recovery_uses_saved_conversation_without_chunks(monkeypatch):
    from SessionManager import session_recovery as recovery

    # A crash before the first chunk must still preserve the conversation.
    summarize = Mock(return_value={"title": "Interrupted", "summary": "A summary"})
    insert = Mock(return_value="episode-id")
    enqueue = Mock()
    close = Mock()
    monkeypatch.setattr(recovery.episodic_summarizer, "summarize_crashed", summarize)
    monkeypatch.setattr(recovery.episodic_memory_store, "insert_episode", insert)
    monkeypatch.setattr(recovery.kg_sleep_queue_db_client, "enqueue_session", enqueue)
    monkeypatch.setattr(recovery.active_sessions_db_client, "close_session", close)

    recovery.finalize_crashed_session({
        "session_id": "session-id",
        "turn_count": 1,
        "full_conversation": [{"role": "user", "content": "Hello"}],
    })

    assert summarize.call_args.kwargs["full_conversation_snippet"] == "user: Hello"
    assert enqueue.call_args.kwargs["conversation_text"] == "user: Hello"
    close.assert_called_once_with("session-id")
