"""Durable rolling chunk summaries.

CHANGED: Persist the source turns before processing. A receipt makes the
SQLite summary append safe to replay after a crash.
"""
from Database import durable_jobs, local_db
import LLMEngine.reflection_worker as reflection_worker
import MemoryManagement.episodic_memory.summarizer as summarizer


def queue_chunk(session_id, turns, *, reflect=False, goal=None, last_error=None, turn_count=0):
    if session_id and turns:
        durable_jobs.enqueue("chunk", dict(session_id=session_id, turns=turns,
            reflect=reflect, goal=goal, last_error=last_error, turn_count=turn_count))


def _process(payload, job_id):
    import json
    conn = local_db.get_connection()
    durable_jobs._connection()
    conn.execute("CREATE TABLE IF NOT EXISTS chunk_receipts (id TEXT PRIMARY KEY, summary TEXT NOT NULL)")
    receipt = conn.execute("SELECT summary FROM chunk_receipts WHERE id=?", (job_id,)).fetchone()
    summary = receipt["summary"] if receipt else summarizer.summarize_chunk(payload["turns"])
    if not summary:
        raise RuntimeError("Chunk summary unavailable")
    # The receipt and session update commit together. A replay uses the same
    # summary even if the model would produce different text on a second run.
    if not receipt:
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing = conn.execute("SELECT summary FROM chunk_receipts WHERE id=?", (job_id,)).fetchone()
            if existing:
                summary = existing["summary"]
            else:
                row = conn.execute("SELECT chunk_summaries FROM active_sessions WHERE session_id=?",
                                   (payload["session_id"],)).fetchone()
                if row is None:
                    raise RuntimeError("Session missing for pending chunk")
                summaries = json.loads(row["chunk_summaries"] or "[]")
                summaries.append(summary)
                conn.execute("UPDATE active_sessions SET chunk_summaries=? WHERE session_id=?",
                             (json.dumps(summaries), payload["session_id"]))
                conn.execute("INSERT INTO chunk_receipts VALUES (?,?)", (job_id, summary))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    if payload["reflect"]:
        from Database.active_sessions_db_client import get_chunk_summaries
        reflection_worker.queue_reflection_job(
            payload["session_id"], get_chunk_summaries(payload["session_id"]),
            goal=payload["goal"], last_error=payload["last_error"],
            turn_count=payload["turn_count"], job_id="reflection-" + job_id)


def start():
    durable_jobs.start("chunk", _process)


def flush_and_wait(timeout=120.0):
    return durable_jobs.flush("chunk", timeout)
