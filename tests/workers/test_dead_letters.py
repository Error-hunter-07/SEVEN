"""Dead-letter jobs remain available for explicit operator recovery."""


def test_exhausted_job_is_retained_and_can_be_requeued():
    from Database.jobs import durable_jobs_db_client as jobs
    # Exercise the real isolated SQLite client through five failed claims.
    job = jobs.enqueue_job("test-dead-letter", {"source": "fixture"})
    for _ in range(5):
        claim = jobs.claim_job("test-dead-letter", "owner", 30)
        assert claim[0] == job
        jobs.retry_job(job, "owner", "TemporaryError")
        conn = __import__("Database.local_db", fromlist=["get_connection"]).get_connection()
        with conn:
            conn.execute("UPDATE durable_jobs SET available=0 WHERE id=?", (job,))
    assert jobs.count_pending_jobs("test-dead-letter") == 0
    assert jobs.requeue_dead_job(job)
    assert jobs.count_pending_jobs("test-dead-letter") == 1
