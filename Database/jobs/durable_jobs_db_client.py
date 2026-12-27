"""SQLite operations for persistent background jobs and chunk receipts."""
import json
import time
import uuid

from Database import local_db
from Database.jobs import chunk_receipts_db_client


def enqueue_job(kind, payload, job_id=None):
    job_id = job_id or uuid.uuid4().hex
    with local_db.join_transaction() as conn:
        conn.execute(
            "INSERT INTO durable_jobs(id,kind,payload,available,created) VALUES(?,?,?,?,?) "
            "ON CONFLICT(id) DO NOTHING",
            (job_id, kind, json.dumps(payload), time.time(), time.time()),
        )
    return job_id


def append_extraction_turn(session_id, turn):
    """Serialize appends with claims. Only collecting rows may change inputs."""
    with local_db.join_transaction() as conn:
        row = conn.execute("""
            SELECT id, payload FROM durable_jobs
            WHERE kind='extraction' AND state='collecting'
              AND json_extract(payload, '$.session_id')=?
        """, (session_id,)).fetchone()
        now = time.time()
        if not row:
            conn.execute("""
                INSERT INTO durable_jobs(id, kind, payload, state, available, created)
                VALUES (?, 'extraction', ?, 'collecting', ?, ?)
            """, (uuid.uuid4().hex, json.dumps({"session_id": session_id, "turns": [turn]}),
                  now, now))
            return False

        payload = json.loads(row["payload"])
        payload["turns"].append(turn)
        ready = len(payload["turns"]) >= 5
        conn.execute("UPDATE durable_jobs SET payload=?, state=? WHERE id=?",
                     (json.dumps(payload), "pending" if ready else "collecting", row["id"]))
        return ready


def release_partial_extractions():
    """Seal short batches at process startup and shutdown."""
    conn = local_db.get_connection()
    with conn:
        conn.execute("""UPDATE durable_jobs SET state='pending'
                        WHERE kind='extraction' AND state='collecting'""")


def claim_job(kind, owner, lease_seconds):
    conn = local_db.get_connection()
    now = time.time()
    # Serialize claims so two workers cannot acquire the same lease.
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("""
            SELECT id,payload FROM durable_jobs WHERE kind=? AND
            ((state='pending' AND available<=?) OR (state='running' AND lease_until<=?))
            ORDER BY created LIMIT 1
        """, (kind, now, now)).fetchone()
        if row:
            conn.execute("""UPDATE durable_jobs SET state='running',owner=?,lease_until=?,
                attempts=attempts+1 WHERE id=?""", (owner, now + lease_seconds, row["id"]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return (row["id"], json.loads(row["payload"])) if row else None


def renew_lease(job_id, owner, lease_seconds):
    conn = local_db.get_connection()
    with conn:
        conn.execute("UPDATE durable_jobs SET lease_until=? WHERE id=? AND owner=?",
                     (time.time() + lease_seconds, job_id, owner))


def retry_job(job_id, owner, error):
    conn = local_db.get_connection()
    with conn:
        row = conn.execute("SELECT attempts FROM durable_jobs WHERE id=? AND owner=?",
                           (job_id, owner)).fetchone()
        if row:
            delay = min(300, 2 ** min(row["attempts"], 8))
            # Retain exhausted payloads for inspection and manual requeue.
            state = "dead" if row["attempts"] >= 5 else "pending"
            conn.execute("""UPDATE durable_jobs SET state=?,owner=NULL,
                lease_until=NULL,available=?,error=? WHERE id=? AND owner=?""",
                         (state, time.time() + delay, error, job_id, owner))


def complete_job(job_id, owner, kind):
    conn = local_db.get_connection()
    with conn:
        result = conn.execute("""UPDATE durable_jobs SET state='done',payload='{}',
            owner=NULL,lease_until=NULL,error=NULL WHERE id=? AND owner=?""", (job_id, owner))
        if result.rowcount and kind == "chunk":
            chunk_receipts_db_client.delete_receipt(job_id)


def count_pending_jobs(kind):
    return local_db.get_connection().execute(
        "SELECT count(*) FROM durable_jobs WHERE kind=? AND state NOT IN ('done','dead','recovered')", (kind,)
    ).fetchone()[0]


def has_pending_session_jobs(kind, session_id):
    return bool(local_db.get_connection().execute("""
        SELECT 1 FROM durable_jobs WHERE kind=? AND state!='done'
        AND json_extract(payload, '$.session_id')=? LIMIT 1
    """, (kind, session_id)).fetchone())

def requeue_dead_job(job_id):
    """Explicitly retry a retained dead-letter payload after operator review."""
    conn = local_db.get_connection()
    with conn:
        return bool(conn.execute("""UPDATE durable_jobs SET state='pending', attempts=0,
            available=?, error=NULL WHERE id=? AND state='dead'""",
            (time.time(), job_id)).rowcount)


def blocking_session_jobs(session_id):
    return bool(local_db.get_connection().execute("""
        SELECT 1 FROM durable_jobs WHERE json_extract(payload,'$.session_id')=?
        AND ((kind='chunk' AND state NOT IN ('done','dead','recovered'))
          OR (kind='extraction' AND state!='done')) LIMIT 1""", (session_id,)).fetchone())


def retire_failed_chunks(session_id):
    local_db.get_connection().execute("""
        UPDATE durable_jobs SET state='recovered', payload='{}'
        WHERE kind='chunk' AND state='dead' AND json_extract(payload,'$.session_id')=?""",
        (session_id,))


def dead_jobs(kind=None):
    return [dict(r) for r in local_db.get_connection().execute("""
        SELECT id,kind,error,attempts FROM durable_jobs
        WHERE state='dead' AND (? IS NULL OR kind=?) ORDER BY created""", (kind, kind))]


def created_at(job_id):
    row = local_db.get_connection().execute(
        "SELECT created FROM durable_jobs WHERE id=?", (job_id,)).fetchone()
    return row[0] if row else None


def running_count():
    return local_db.get_connection().execute(
        "SELECT COUNT(*) FROM durable_jobs WHERE state='running'").fetchone()[0]
