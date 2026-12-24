"""Persistent background jobs in the same SQLite database as session state."""
import json
import threading
import time
import uuid

from Database import local_db
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)
_wake = threading.Condition()
_workers = {}
_LEASE_SECONDS = 120


def _connection():
    conn = local_db.get_connection()
    # Keep job records in SQLite before acknowledging the producer. A lease
    # allows another process to recover work abandoned by a crashed worker.
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS durable_jobs (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
            available REAL NOT NULL, owner TEXT, lease_until REAL,
            error TEXT, created REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS durable_jobs_ready
            ON durable_jobs(kind, state, available);
    """)
    return conn


def enqueue(kind, payload, job_id=None):
    """Commit the payload before returning; a repeated explicit ID is safe."""
    job_id = job_id or uuid.uuid4().hex
    conn = _connection()
    with conn:
        conn.execute(
            "INSERT OR IGNORE INTO durable_jobs(id,kind,payload,available,created) VALUES(?,?,?,?,?)",
            (job_id, kind, json.dumps(payload), time.time(), time.time()),
        )
    with _wake:
        _wake.notify_all()
    return job_id


def _claim(kind, owner):
    conn = _connection()
    now = time.time()
    # BEGIN IMMEDIATE serializes claims across processes. Expired leases are
    # eligible for replay after a crash, including a crash before acknowledgement.
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("""
            SELECT id,payload FROM durable_jobs WHERE kind=? AND
            ((state='pending' AND available<=?) OR (state='running' AND lease_until<=?))
            ORDER BY created LIMIT 1
        """, (kind, now, now)).fetchone()
        if row:
            conn.execute("""
                UPDATE durable_jobs SET state='running', owner=?, lease_until=?,
                attempts=attempts+1 WHERE id=?
            """, (owner, now + _LEASE_SECONDS, row["id"]))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return (row["id"], json.loads(row["payload"])) if row else None


def _renew(job_id, owner, stopped):
    # Model requests may exceed a lease. Renew while the handler is alive so
    # a second worker cannot reclaim a long-running job during normal operation.
    while not stopped.wait(_LEASE_SECONDS / 3):
        try:
            conn = _connection()
            with conn:
                conn.execute("UPDATE durable_jobs SET lease_until=? WHERE id=? AND owner=?",
                             (time.time() + _LEASE_SECONDS, job_id, owner))
        except Exception:
            log.exception("Could not renew job lease %s", job_id)


def _run(kind, handler):
    owner = uuid.uuid4().hex
    while True:
        try:
            job = _claim(kind, owner)
            if not job:
                with _wake:
                    _wake.wait(timeout=1)
                continue
            job_id, payload = job
            stopped = threading.Event()
            renewer = threading.Thread(target=_renew, args=(job_id, owner, stopped), daemon=True)
            renewer.start()
            error = None
            try:
                handler(payload, job_id)
            except Exception as exc:
                error = type(exc).__name__  # Avoid persisting sensitive payloads in error text.
                log.exception("Durable %s job %s failed; retained for retry", kind, job_id)
            finally:
                stopped.set()
                renewer.join()
            conn = _connection()
            with conn:
                if error:
                    row = conn.execute("SELECT attempts FROM durable_jobs WHERE id=?", (job_id,)).fetchone()
                    delay = min(300, 2 ** min(row["attempts"], 8))
                    conn.execute("""UPDATE durable_jobs SET state='pending',owner=NULL,
                        lease_until=NULL,available=?,error=? WHERE id=? AND owner=?""",
                                 (time.time() + delay, error, job_id, owner))
                else:
                    # Retain the ID as an acknowledgement for idempotent enqueue.
                    # Remove the payload to reduce long-term sensitive data retention.
                    conn.execute("""UPDATE durable_jobs SET state='done',payload='{}',
                        owner=NULL,lease_until=NULL,error=NULL WHERE id=? AND owner=?""",
                                 (job_id, owner))
                    if kind == "chunk":
                        conn.execute("DELETE FROM chunk_receipts WHERE id=?", (job_id,))
            with _wake:
                _wake.notify_all()
        except Exception:
            log.exception("Durable %s worker failed", kind)
            with _wake:
                _wake.wait(timeout=2)


def start(kind, handler):
    with _wake:
        if kind not in _workers:
            thread = threading.Thread(target=_run, args=(kind, handler), daemon=True,
                                      name=f"Durable-{kind}")
            _workers[kind] = thread
            thread.start()


def flush(kind, timeout=120):
    """Wait for durable acknowledgements; timed-out jobs remain on disk."""
    deadline = time.monotonic() + timeout
    while True:
        count = _connection().execute(
            "SELECT count(*) FROM durable_jobs WHERE kind=? AND state!='done'", (kind,)
        ).fetchone()[0]
        if not count:
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        with _wake:
            _wake.wait(min(remaining, 1))


def has_pending_session(kind, session_id):
    # CHANGED: Keep the session row until its queued chunks are acknowledged.
    return bool(_connection().execute("""
        SELECT 1 FROM durable_jobs WHERE kind=? AND state!='done'
        AND json_extract(payload, '$.session_id')=? LIMIT 1
    """, (kind, session_id)).fetchone())
