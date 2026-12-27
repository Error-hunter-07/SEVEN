"""Receipt writes participate in the caller's transaction."""
from Database import local_db


def get_chunk_receipt(job_id):
    row = local_db.get_connection().execute(
        "SELECT summary FROM chunk_receipts WHERE id=?", (job_id,)
    ).fetchone()
    return row["summary"] if row else None


def insert_receipt(job_id, summary):
    local_db.get_connection().execute("INSERT INTO chunk_receipts VALUES (?,?)", (job_id, summary))


def delete_receipt(job_id):
    local_db.get_connection().execute("DELETE FROM chunk_receipts WHERE id=?", (job_id,))
