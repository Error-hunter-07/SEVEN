from types import SimpleNamespace


def test_background_falls_back_to_main_endpoint_and_model(monkeypatch):
    from GlobalHelpers import config
    from LLMEngine import llm_request_lock as requests

    monkeypatch.setattr(config, "settings", SimpleNamespace(
        background_llm_model_path="", llm_model="main"
    ))
    sent = []
    monkeypatch.setattr(requests.requests, "post", lambda url, **kw: sent.append((url, kw)) or "ok")
    payload = {"model": "background", "messages": []}
    assert requests.post_completion(payload, role="background") == "ok"
    assert sent[0][0] == requests._ENDPOINTS["main"][0]
    assert sent[0][1]["json"]["model"] == "main"
    assert payload["model"] == "background"


def test_configured_background_keeps_its_endpoint(monkeypatch):
    from GlobalHelpers import config
    from LLMEngine import llm_request_lock as requests

    monkeypatch.setattr(config, "settings", SimpleNamespace(background_llm_model_path="small.gguf"))
    sent = []
    monkeypatch.setattr(requests.requests, "post", lambda url, **kw: sent.append((url, kw)) or "ok")
    requests.post_completion({"model": "small"}, role="background")
    assert sent[0][0] == requests._ENDPOINTS["background"][0]
    assert sent[0][1]["json"]["model"] == "small"


def test_completed_chunk_schedules_reflection_after_persistence(monkeypatch):
    from LLMEngine import chunk_summary_worker as worker

    events = []
    monkeypatch.setattr(worker.summarizer, "summarize_chunk", lambda turns: "summary")
    monkeypatch.setattr(worker.active_sessions_db_client, "append_chunk_summary",
                        lambda sid, text: events.append("saved") or True)
    monkeypatch.setattr(worker.active_sessions_db_client, "get_chunk_summaries", lambda sid: ["summary"])
    monkeypatch.setattr(worker.reflection_worker, "queue_reflection_job",
                        lambda *args, **kwargs: events.append((args, kwargs)))
    worker.start()
    worker.queue_chunk("session", [("question", "answer")], reflect=True, turn_count=5)
    assert worker.flush_and_wait(timeout=3)
    assert events[0] == "saved"
    assert events[1][0] == ("session", ["summary"])
    assert events[1][1]["turn_count"] == 5


def test_reflection_flush_waits_for_active_job(monkeypatch):
    import threading
    from LLMEngine import reflection_worker as worker

    entered = threading.Event()
    release = threading.Event()

    def process(job):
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
