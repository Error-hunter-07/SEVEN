from types import SimpleNamespace


def _response():
    return SimpleNamespace(raise_for_status=lambda: None,
                           json=lambda: {"choices": [{"message": {"content": "ok"}}]})


def test_background_falls_back_to_main_endpoint_and_model(monkeypatch):
    from GlobalHelpers import config
    from LLMEngine import llama_cpp_client as transport

    monkeypatch.setattr(config, "settings", SimpleNamespace(
        background_llm_model_path="", llm_model="main"
    ))
    sent = []
    monkeypatch.setattr(transport.requests, "post", lambda url, **kw: sent.append((url, kw)) or _response())
    payload = {"model": "background", "messages": []}
    assert transport.client.complete(payload, role="background").content == "ok"
    assert sent[0][0] == "http://127.0.0.1:8081/v1/chat/completions"
    assert sent[0][1]["json"]["model"] == "main"
    assert payload["model"] == "background"


def test_configured_background_keeps_its_endpoint(monkeypatch):
    from GlobalHelpers import config
    from LLMEngine import llama_cpp_client as transport

    monkeypatch.setattr(config, "settings", SimpleNamespace(background_llm_model_path="small.gguf"))
    sent = []
    monkeypatch.setattr(transport.requests, "post", lambda url, **kw: sent.append((url, kw)) or _response())
    transport.client.complete({"model": "small"}, role="background")
    assert sent[0][0] == "http://127.0.0.1:8082/v1/chat/completions"
    assert sent[0][1]["json"]["model"] == "small"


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
