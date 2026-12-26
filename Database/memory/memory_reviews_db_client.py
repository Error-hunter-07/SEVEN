"""Persist unresolved semantic conflicts for later user review."""
import json
from Database import local_db


def add_review(memory_id, candidate_ids):
    # Idempotent insertion allows a retried extraction to retain one review.
    conn = local_db.get_connection()
    with conn:
        conn.execute("""INSERT OR IGNORE INTO memory_reviews(memory_id, candidate_ids)
                        VALUES (?, ?)""", (memory_id, json.dumps(candidate_ids)))


def pending_reviews():
    rows = local_db.get_connection().execute(
        "SELECT * FROM memory_reviews WHERE state='pending' ORDER BY created_at"
    ).fetchall()
    return [dict(row, candidate_ids=json.loads(row["candidate_ids"])) for row in rows]
