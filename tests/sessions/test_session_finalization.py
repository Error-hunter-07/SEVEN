from unittest.mock import Mock
import pytest


def test_resume_after_episode_and_graph_failures(monkeypatch):
    from SessionManager import session_finalization as final
    sid = "retry-finalization"
    final.sessions.start_session(sid)
    insert = Mock(side_effect=[None, "stored"])
    monkeypatch.setattr(final.episodes, "insert_episode", insert)
    assert not final.finalize_session("text", session_id=sid, related_semantic_memory_ids=[])
    assert final.sessions.is_session_active(sid)
    with monkeypatch.context() as patch:
        patch.setattr(final.graph, "enqueue_session", lambda **kwargs: False)
        with pytest.raises(RuntimeError):
            final.resume_finalization(sid)
    assert final.sessions.is_session_active(sid)
    assert final.resume_finalization(sid)
    assert final.resume_finalization(sid) is None
    assert not final.sessions.is_session_active(sid)
    assert insert.call_args_list[0] == insert.call_args_list[1]
    assert insert.call_count == 2
