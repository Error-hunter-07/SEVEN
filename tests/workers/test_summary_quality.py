from unittest.mock import Mock

from LLMEngine.workers import durable_jobs_worker, reflection_worker
from MemoryManagement.episodic_memory import episode_summarizer as summaries


def test_failed_retry_preserves_every_turn(monkeypatch):
    marker = "Unconfirmed actions: NO_RESULTS"
    model = Mock(side_effect=[marker, None])
    monkeypatch.setattr(summaries, "_call_llm_text", model)
    turns = [(f"Topic{i} " + "detail " * 60, marker + "\nNo matches.") for i in range(5)]
    note = summaries.summarize_chunk(turns)
    assert model.call_count == 2
    assert all("NO_RESULTS" not in call.args[1] for call in model.call_args_list)
    assert "NO_RESULTS" not in note and len(note) <= 1500
    assert all(f"Topic{i}" in note for i in range(5))


def test_session_rejects_empty_narrative(monkeypatch):
    fallback = dict(title="Trip", summary="train " * 60, key_topics=[])
    assert summaries._normalize_result({"summary": "Nothing found."}, fallback) == fallback
    assert not summaries._looks_too_thin("Trains were unavailable.", ["short"])


def test_reflection_identity_tracks_evidence(monkeypatch):
    queue = Mock()
    monkeypatch.setattr(durable_jobs_worker, "enqueue", queue)
    for trigger, text in [("chunk", "first"), ("session_end", "first"), ("session_end", "new")]:
        reflection_worker.queue_reflection_job("s", [text], turn_count=5, trigger=trigger)
    first, second, changed = [c.kwargs["job_id"] for c in queue.call_args_list]
    assert first == second and changed != first


def test_graph_defers_failed_evidence_read(monkeypatch):
    from KnowledgeGraph import memory_selector as selector
    rows = [{"session_id": "bad"}, {"session_id": "good"}]
    monkeypatch.setattr(selector, "get_pending_sessions", lambda limit: rows)
    monkeypatch.setattr(selector, "_fetch_episode_text", Mock(side_effect=[OSError(), "ok"]))
    assert [b.session_id for b in selector.get_next_batch()] == ["good"]
