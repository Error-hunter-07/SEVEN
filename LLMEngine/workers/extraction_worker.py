"""Persist every turn and extract semantic facts in batches of five."""
from Database.jobs import durable_jobs_db_client as jobs
from LLMEngine.workers import durable_jobs_worker as durable_jobs
from MemoryManagement.semantic_memory.memory_extractor import extract_and_store_batch


def _process(payload, job_id):
    # Older installations may still have single-turn jobs awaiting replay.
    turns = payload["turns"] if "turns" in payload else [payload["turn"]]
    # Replay uses the persisted origin even if the worker has no session context.
    from MemoryManagement.semantic_memory.memory_write_context import source_time
    token = source_time.set(jobs.created_at(job_id))
    try:
        extract_and_store_batch([tuple(turn) for turn in turns], strict=True,
                                session_id=payload.get("session_id"), job_id=job_id)
    finally:
        source_time.reset(token)


def queue_turn(session_id: str, user_message: str, assistant_activity: str) -> None:
    if user_message or assistant_activity:
        if jobs.append_extraction_turn(session_id, [user_message, assistant_activity]):
            durable_jobs.notify_workers()


def start() -> None:
    jobs.release_partial_extractions()
    durable_jobs.start("extraction", _process)


def flush_and_wait(timeout: float = 120.0) -> bool:
    jobs.release_partial_extractions()
    durable_jobs.notify_workers()
    return durable_jobs.flush("extraction", timeout)
