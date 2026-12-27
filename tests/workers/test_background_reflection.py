def test_completed_chunk_schedules_reflection(monkeypatch):
    # A persisted chunk schedules one replay-safe reflection job.
    from Database.sessions import active_sessions_db_client as sessions
    from LLMEngine.workers import chunk_summary_worker as worker
    import uuid

    sid = str(uuid.uuid4())
    sessions.start_session(sid)
    events = []
    monkeypatch.setattr(worker.summarizer, "summarize_chunk", lambda turns: "summary")
    monkeypatch.setattr(worker.reflection_worker, "queue_reflection_job",
                        lambda *args, **kwargs: events.append((args, kwargs)))
    payload = dict(session_id=sid, turns=[("q", "a")], reflect=True,
                   goal=None, last_error=None, turn_count=5)
    try:
        worker._process(payload, "test-chunk")
        worker._process(payload, "test-chunk")
        assert sessions.get_chunk_summaries(sid) == ["summary"]
        assert events[0][1]["job_id"] == events[1][1]["job_id"]
    finally:
        sessions.close_session(sid)


def test_reflection_flush_waits_for_active_job(monkeypatch):
    import threading
    from LLMEngine.workers import reflection_worker as worker

    entered = threading.Event()
    release = threading.Event()

    def process(job, job_id):
        entered.set()
        release.wait(3)

    monkeypatch.setattr(worker, "_process_job", process)
    worker.start()
    worker.queue_reflection_job("session", ["summary"], turn_count=5)
    try:
        assert entered.wait(2)
        assert not worker.flush_and_wait(timeout=0.01)
    finally:
        release.set()
        assert worker.flush_and_wait(timeout=3)
