"""Own service startup and graceful shutdown for the local application."""
from contextlib import contextmanager
from SessionManager.session_ownership import exclusive_owner
from SessionManager.session_generator import generate_universal_session_id

from Database import chroma_db, local_db
from GlobalHelpers.logger import configure_logging, get_logger
from LLMEngine.agent_turn_service import AgentTurnService
from LLMEngine.workers import extraction_worker, chunk_summary_worker, reflection_worker
from MemoryManagement.episodic_memory import episodic_memory_lifecycle
from MemoryManagement.semantic_memory import semantic_memory_lifecycle
from MemoryManagement.semantic_memory.semantic_memory_store import semantic_memory
from MemoryManagement.working_memory import working_memory_lifecycle
from Runtime import background_process, process_manager
from SessionManager.session_lifecycle import on_session_start, on_session_end

log = get_logger(__name__)


@contextmanager
def application(*, require_chroma=False, on_stage=None):
    """Keep both model servers available until the last session flush."""
    with exclusive_owner(), _running_application(require_chroma=require_chroma, on_stage=on_stage) as service:
        yield service


@contextmanager
def _running_application(*, require_chroma=False, on_stage=None):
    stage = on_stage or (lambda _: None)
    configure_logging()
    stage("Opening local storage")
    local_db.initialize()
    chroma_db.start()
    stage("Loading language models")
    main = process_manager.bootstrap_all_models()
    try:
        stage("Preparing memory")
        if chroma_db.wait_for_chroma(timeout=120):
            semantic_memory.attach_backend(chroma_db.semantic_memory_db)
            semantic_memory.recover()
            semantic_memory_lifecycle.start(chroma_db.semantic_memory_db)
        elif require_chroma:
            raise RuntimeError("Desktop startup requires both Chroma collections")
        else:
            log.warning("Vector storage unavailable. Memory jobs may need a retry.")

        # Replay chunks before recovery can retire their session snapshots.
        extraction_worker.start()
        chunk_summary_worker.start()
        reflection_worker.start()
        chunk_summary_worker.flush_and_wait(timeout=5)
        stage("Starting session")
        service = AgentTurnService(generate_universal_session_id())
        with service.context.bind():
            handler = on_session_start(service.session_id)
            try:
                working_memory_lifecycle.start()
                episodic_memory_lifecycle.start()
                # Reminders share the application's exclusive session lifetime.
                from Runtime.reminders import running
                with running():
                    yield service
            finally:
                try:
                    _flush_session(service)
                finally:
                    if handler is not None:
                        import logging
                        logging.getLogger().removeHandler(handler)
                        handler.close()
    finally:
        try:
            from LLMEngine.workers import durable_jobs_worker
            try:
                durable_jobs_worker.stop_all()
            finally:
                main.stop_from_cli()
        finally:
            background_process.stop_if_running()


def _flush_session(service):
    try:
        extraction_worker.flush_and_wait(timeout=120)
    except Exception:
        log.exception("Failed to flush extraction worker during shutdown (non-fatal).")
    try:
        service.flush_pending_chunk(timeout=120)
    except Exception:
        log.exception("Failed to flush chunk summary worker during shutdown (non-fatal).")
    try:
        on_session_end(service.session_id)
    except Exception:
        log.exception("on_session_end failed during shutdown (non-fatal).")
    try:
        if not reflection_worker.flush_and_wait(timeout=60):
            log.warning("Reflection work remains at shutdown.")
    except Exception:
        log.exception("Failed to flush reflection worker during shutdown.")
