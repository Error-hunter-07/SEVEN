"""Run persistent background jobs with leases and retries."""
import threading
import time
import uuid
from collections.abc import Callable

from Database.jobs import durable_jobs_db_client as jobs
from GlobalHelpers.logger import get_logger

JobHandler = Callable[[dict, str], None]

log = get_logger(__name__)
_wake = threading.Condition()
_workers = {}
_shutdown = threading.Event()
_LEASE_SECONDS = 120


def enqueue(kind, payload, job_id=None):
    job_id = jobs.enqueue_job(kind, payload, job_id)
    notify_workers()
    return job_id


def notify_workers():
    with _wake:
        _wake.notify_all()


def _renew(job_id, owner, stopped):
    # A model request can outlast the initial lease. Renew it while the
    # handler is active so another process does not reclaim the same job.
    # If the process dies, renewal stops and the lease can expire naturally.
    while not stopped.wait(_LEASE_SECONDS / 3):
        try:
            jobs.renew_lease(job_id, owner, _LEASE_SECONDS)
        except Exception:
            log.exception("Could not renew job lease %s", job_id)


def _run(kind: str, handler: JobHandler):
    owner = uuid.uuid4().hex
    while not _shutdown.is_set():
        try:
            job = jobs.claim_job(kind, owner, _LEASE_SECONDS)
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
                error = type(exc).__name__
                log.exception("Durable %s job %s failed; retained for retry", kind, job_id)
            finally:
                stopped.set()
                renewer.join()
            if error:
                # The client schedules a later attempt in SQLite. Keeping
                # the payload allows the worker to resume after a restart.
                jobs.retry_job(job_id, owner, error)
            else:
                # Acknowledge only after the handler returns successfully.
                # A crash before this point can cause replay, so handlers
                # need their own protection against duplicate writes.
                jobs.complete_job(job_id, owner, kind)
            with _wake:
                _wake.notify_all()
        except Exception:
            log.exception("Durable %s worker failed", kind)
            with _wake:
                _wake.wait(timeout=2)


def start(kind: str, handler: JobHandler) -> None:
    with _wake:
        if kind not in _workers:
            _shutdown.clear()
            thread = threading.Thread(target=_run, args=(kind, handler), daemon=True,
                                      name=f"Durable-{kind}")
            _workers[kind] = thread
            thread.start()


def flush(kind, timeout=120):
    """Wait for acknowledgements. Timed-out jobs remain in SQLite."""
    deadline = time.monotonic() + timeout
    while jobs.count_pending_jobs(kind):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        with _wake:
            _wake.wait(min(remaining, 1))
    return not jobs.dead_jobs(kind)


def stop_all():
    _shutdown.set()
    notify_workers()
    for thread in list(_workers.values()):
        thread.join()
    _workers.clear()
