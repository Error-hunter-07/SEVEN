"""Durable semantic extraction worker.

CHANGED: Each turn is committed to SQLite before queue_turn returns. Failed
model calls remain pending for retry after a restart.
"""
from LLMEngine.workers import durable_jobs_worker as durable_jobs
from MemoryManagement.semantic_memory.memory_extractor import extract_and_store_batch


def _process(payload, job_id):
    # A single persisted turn is the retry unit. Extraction validates model
    # errors in strict mode so a failed request cannot be acknowledged as empty.
    extract_and_store_batch([tuple(payload["turn"])], strict=True)


def queue_turn(user_message: str, assistant_activity: str) -> None:
    if user_message or assistant_activity:
        durable_jobs.enqueue("extraction", {"turn": [user_message, assistant_activity]})


def start() -> None:
    durable_jobs.start("extraction", _process)


def flush_and_wait(timeout: float = 120.0) -> bool:
    return durable_jobs.flush("extraction", timeout)
