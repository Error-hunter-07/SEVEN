def test_chunk_worker_flush_waits_until_summary_is_persisted(monkeypatch):
    # The worker now acknowledges only after the SQLite update commits.
    from LLMEngine.workers import chunk_summary_worker as worker
    from Database.sessions import active_sessions_db_client as sessions
    import uuid

    sid = str(uuid.uuid4())
    sessions.start_session(sid)
    monkeypatch.setattr(worker.summarizer, "summarize_chunk", lambda turns: "summary")
    worker.start()
    worker.queue_chunk(sid, [("last user turn", "last answer")])
    assert worker.flush_and_wait(timeout=3)
    assert sessions.get_chunk_summaries(sid) == ["summary"]
    sessions.close_session(sid)
