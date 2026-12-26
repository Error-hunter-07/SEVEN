"""Exercise durable semantic batches without a live model."""
import sqlite3

import pytest


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    from Database.jobs import durable_jobs_db_client
    from Database import local_db

    conn = sqlite3.connect(tmp_path / "jobs.db")
    conn.row_factory = sqlite3.Row
    local_db._ensure_durable_jobs_schema(conn)
    # Extraction replay also persists generated facts in the isolated database.
    local_db._ensure_job_results_schema(conn)
    monkeypatch.setattr(local_db, "get_connection", lambda: conn)
    yield durable_jobs_db_client
    conn.close()


def test_fifth_turn_releases_one_ordered_batch(jobs, monkeypatch):
    from LLMEngine.workers import extraction_worker as worker
    from MemoryManagement.semantic_memory import memory_extractor

    prompts = []

    def extract(text, strict):
        assert strict
        prompts.append(text)
        return []

    monkeypatch.setattr(memory_extractor, "_extract_facts_from_snippet", extract)
    for i in range(5):
        worker.queue_turn("session", f"message{i}", "x" * 7000)
        assert jobs.count_pending_jobs("extraction") == 1
        if i < 4:
            assert jobs.claim_job("extraction", "worker", 120) is None

    job_id, payload = jobs.claim_job("extraction", "worker", 120)
    worker._process(payload, job_id)
    assert len(prompts) == 1
    assert len(prompts[0]) <= 6000
    assert [line for line in prompts[0].splitlines() if line.startswith("User:")] == [
        f"User: message{i}" for i in range(5)
    ]
    jobs.retry_job(job_id, "worker", "temporary")
    worker.queue_turn("session", "sixth", "reply")
    assert jobs.count_pending_jobs("extraction") == 2
    conn = jobs.local_db.get_connection()
    with conn:
        conn.execute("UPDATE durable_jobs SET available=0 WHERE id=?", (job_id,))
    assert jobs.claim_job("extraction", "worker", 120) == (job_id, payload)
    assert jobs.claim_job("extraction", "worker", 120) is None


def test_restart_and_shutdown_release_partial_batches(jobs, monkeypatch):
    from LLMEngine.workers import extraction_worker as worker

    monkeypatch.setattr(worker.durable_jobs, "start", lambda *args: None)
    monkeypatch.setattr(worker.durable_jobs, "flush", lambda *args: True)
    worker.queue_turn("a", "first", "reply")
    worker.queue_turn("b", "second", "reply")
    worker.start()
    batches = [jobs.claim_job("extraction", "worker", 120)[1] for _ in range(2)]
    assert {b["session_id"]: b["turns"] for b in batches} == {
        "a": [["first", "reply"]], "b": [["second", "reply"]]
    }
    worker.queue_turn("c", "last", "reply")
    worker.flush_and_wait()
    assert jobs.claim_job("extraction", "worker", 120)[1]["turns"] == [["last", "reply"]]


def test_legacy_job(monkeypatch):
    from LLMEngine.workers import extraction_worker as worker

    calls = []
    monkeypatch.setattr(worker, "extract_and_store_batch",
                        lambda turns, strict, **kwargs: calls.append((turns, strict)))
    worker._process({"turn": ["old", "reply"]}, "legacy")
    assert calls == [([("old", "reply")], True)]
