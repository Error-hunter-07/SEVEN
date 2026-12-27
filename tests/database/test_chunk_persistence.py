"""The session and receipt clients must use the same transaction."""
import uuid
import pytest


def test_receipt_failure_rolls_back_session_summary(monkeypatch):
    from Database.sessions import active_sessions_db_client as sessions
    from Database.jobs import chunk_receipts_db_client as receipts
    from MemoryManagement.episodic_memory import chunk_persistence

    session_id, job_id = uuid.uuid4().hex, uuid.uuid4().hex
    sessions.start_session(session_id)

    def fail(*args):
        raise RuntimeError("injected receipt failure")

    try:
        with monkeypatch.context() as patch:
            patch.setattr(receipts, "insert_receipt", fail)
            with pytest.raises(RuntimeError, match="receipt failure"):
                chunk_persistence.save_chunk_summary(job_id, session_id, "first", 5, 5)
        assert sessions.get_chunk_summaries(session_id) == []
        assert receipts.get_chunk_receipt(job_id) is None
        for _ in range(2):
            chunk_persistence.save_chunk_summary(job_id, session_id, "first", 5, 5)
        assert sessions.get_chunk_summaries(session_id) == ["first"]
        assert receipts.get_chunk_receipt(job_id) == "first"
    finally:
        sessions.close_session(session_id)
