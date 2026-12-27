"""Durable rolling chunk summaries.

CHANGED: Persist the source turns before processing. A receipt makes the
SQLite summary append safe to replay after a crash.
"""
from LLMEngine.workers import durable_jobs_worker as durable_jobs
from Database.jobs import chunk_receipts_db_client
from MemoryManagement.episodic_memory import chunk_persistence
import LLMEngine.workers.reflection_worker as reflection_worker
import MemoryManagement.episodic_memory.episode_summarizer as summarizer


def queue_chunk(session_id, turns, *, reflect=False, goal=None, last_error=None, turn_count=0):
    if session_id and turns:
        durable_jobs.enqueue("chunk", dict(session_id=session_id, turns=turns,
            reflect=reflect, goal=goal, last_error=last_error, turn_count=turn_count))


def _process(payload, job_id):
    receipt = chunk_receipts_db_client.get_chunk_receipt(job_id)
    if not receipt:
        summary = summarizer.summarize_chunk(payload["turns"])
        if not summary:
            raise RuntimeError("Chunk summary unavailable")
        # The DB client commits the receipt and session update together.
        chunk_persistence.save_chunk_summary(
            job_id, payload["session_id"], summary, payload["turn_count"], len(payload["turns"]))
    if payload["reflect"]:
        from Database.sessions.active_sessions_db_client import get_chunk_summaries
        reflection_worker.queue_reflection_job(
            payload["session_id"], get_chunk_summaries(payload["session_id"]),
            goal=payload["goal"], last_error=payload["last_error"],
            turn_count=payload["turn_count"], job_id="reflection-" + job_id)


def start():
    durable_jobs.start("chunk", _process)


def flush_and_wait(timeout=120.0):
    return durable_jobs.flush("chunk", timeout)
