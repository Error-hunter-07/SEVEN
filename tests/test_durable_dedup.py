"""Regression checks for replay and mixed-format tool responses."""
import json
import time
import uuid


def test_mixed_tool_calls_execute_once(monkeypatch):
    from ToolCalling import tool_executor as executor

    calls = []
    monkeypatch.setattr(executor, "_run_call",
                        lambda call: calls.append(call) or "result")
    # CHANGED: JSON key order differs across formats; the action is identical.
    tagged = '<tool_call>{"tool":"save","arguments":{"b":2,"a":1}}</tool_call>'
    native = [{"id": "n1", "function": {"name": "save", "arguments": '{"a":1,"b":2}'}}]
    result = executor.execute_tool_calls(tagged, native)
    assert len(calls) == 1
    assert result == {"n1": "result", "tag-0": "result"}


def test_invalid_native_does_not_block_valid_tag(monkeypatch):
    from ToolCalling import tool_executor as executor

    calls = []
    monkeypatch.setattr(executor, "_run_call",
                        lambda call: calls.append(call) or "result")
    result = executor.execute_tool_calls(
        '<tool_call>{"tool":"save","arguments":{"a":1}}</tool_call>',
        [{"id": "n", "function": {"name": "save", "arguments": "{"}}])
    assert len(calls) == 2  # Invalid native is reported; valid tag remains usable.
    assert calls[0]["invalid_arguments"]
    assert result["tag-0"] == "result"


def test_durable_lease_reclaims_abandoned_job():
    from LLMEngine.workers import durable_jobs_worker as jobs
    from Database.jobs import durable_jobs_db_client as client
    from Database import local_db

    # An expired lease simulates a worker that died before acknowledging.
    kind = "test-" + uuid.uuid4().hex
    job_id = jobs.enqueue(kind, {"value": 42})
    assert client.claim_job(kind, "dead", 120)[0] == job_id
    conn = local_db.get_connection()
    with conn:
        conn.execute("UPDATE durable_jobs SET lease_until=? WHERE id=?", (time.time()-1, job_id))
    assert client.claim_job(kind, "new", 120) == (job_id, {"value": 42})
    with conn:
        conn.execute("DELETE FROM durable_jobs WHERE id=?", (job_id,))


def test_reflection_replay_uses_one_row():
    from Database.memory import working_memory_db_client as memory
    from LLMEngine.workers import reflection_worker

    # Replaying the same durable job must not insert a second directive.
    directives = [{"directive": "Ask for the target platform", "confidence": 0.8}]
    sid = str(uuid.uuid4())
    assert reflection_worker._write_reflections(sid, directives, job_id=sid) == 1
    assert reflection_worker._write_reflections(sid, directives, job_id=sid) == 1
    assert len(memory.get_by_type(sid, "reflection")) == 1


def test_failed_job_is_retained_and_retried():
    from LLMEngine.workers import durable_jobs_worker as jobs
    from Database import local_db

    kind = "test-" + uuid.uuid4().hex
    attempts = []

    def handler(payload, job_id):
        attempts.append(payload)
        if len(attempts) == 1:
            raise RuntimeError("temporary failure")

    job_id = jobs.enqueue(kind, {"value": 1})
    jobs.start(kind, handler)
    deadline = time.monotonic() + 3
    while not attempts and time.monotonic() < deadline:
        time.sleep(0.02)
    conn = local_db.get_connection()
    # Advance the retry time in the test database without sleeping for backoff.
    while time.monotonic() < deadline:
        row = conn.execute("SELECT state,error FROM durable_jobs WHERE id=?", (job_id,)).fetchone()
        if row and row["state"] == "pending" and row["error"]:
            with conn:
                conn.execute("UPDATE durable_jobs SET available=0 WHERE id=?", (job_id,))
            break
        time.sleep(0.02)
    assert jobs.flush(kind, timeout=5)
    assert len(attempts) == 2
