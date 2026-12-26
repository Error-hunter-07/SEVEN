import uuid
from unittest.mock import Mock

from Runtime import application as app
from SessionManager import session_lifecycle as lifecycle
from Database.sessions import active_sessions_db_client as sessions
from Database.knowledge_graph import kg_sleep_queue_db_client as graph
from MemoryManagement.episodic_memory.chunk_persistence import save_chunk_summary


def test_shutdown_includes_uncovered_turn_on_enqueue_failure(monkeypatch):
    sid = uuid.uuid4().hex
    sessions.start_session(sid)
    for i in range(1, 7):
        assert sessions.record_completed_turn(sid, (f"q{i}", f"answer{i}"))
    save_chunk_summary(uuid.uuid4().hex, sid, "First five", 5, 5)
    service = app.AgentTurnService(sid)
    service.pending_chunk = [("q6", "answer6")]
    monkeypatch.setattr(app.extraction_worker, "flush_and_wait", Mock(return_value=True))
    monkeypatch.setattr(app.chunk_summary_worker, "queue_chunk", Mock(side_effect=OSError))
    monkeypatch.setattr(app.reflection_worker, "queue_reflection_job", Mock())
    monkeypatch.setattr(app.reflection_worker, "flush_and_wait", Mock(return_value=True))
    monkeypatch.setattr(lifecycle.episodic_summarizer, "_call_llm_json", Mock(return_value=None))
    monkeypatch.setattr(lifecycle.episodic_memory_store, "insert_episode", Mock(return_value="ep"))
    with service.context.bind():
        app._flush_session(service)
    assert "answer6" in graph.get_session_entry(sid)["conversation_text"]
