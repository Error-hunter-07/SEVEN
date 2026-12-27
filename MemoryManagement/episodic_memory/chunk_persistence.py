"""Commit a chunk and its replay receipt together."""
from Database import local_db
from Database.jobs import chunk_receipts_db_client as receipts
from Database.sessions import active_sessions_db_client as sessions


def save_chunk_summary(job_id, session_id, summary, end=0, size=0):
    with local_db.atomic_transaction():
        if receipts.get_chunk_receipt(job_id) is None:
            sessions.append_chunk_range(session_id, summary, end, size)
            receipts.insert_receipt(job_id, summary)
