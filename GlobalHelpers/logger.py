"""
GlobalHelpers/logger.py

Centralized logging configuration with session-aware context injection.

Every log line includes the current session_id via a contextvars.ContextVar,
which propagates correctly into background threads (extraction_worker,
chunk_summary_worker, reflection_worker) via contextvars.copy_context().

Three handler layers:
  1. app.log   — INFO+ rotating file (5MB × 5 backups)
  2. errors.log — WARNING+ rotating file (5MB × 5 backups)
  3. console   — INFO+ to stdout

A per-session file handler can be attached at session start for full
debug-level logging of that session only.

Windows UTF-8 fix: both stdout and stderr are reconfigured to UTF-8
with errors="replace" at module load time, preventing UnicodeEncodeError
when log messages contain ₹, emoji, or non-English scripts.
"""

# GlobalHelpers/logger.py
import logging
import os
import contextvars
from datetime import datetime
from logging.handlers import RotatingFileHandler
import sys

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
SESSION_DIR = os.path.join(LOG_DIR, "sessions")
os.makedirs(SESSION_DIR, exist_ok=True)

# BUG FIX: on Windows, sys.stdout/sys.stderr default to the legacy console
# codepage (cp1252), which can't represent characters like ₹ (U+20B9),
# emoji, or many non-English scripts. Any log message containing such a
# character crashes the console handler with UnicodeEncodeError.
# Reconfigure both streams to UTF-8 with errors="replace" so an
# unencodable character degrades to a substitute glyph instead of
# crashing the whole logging call (and therefore the whole turn).
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass  # best-effort — don't let a console quirk block startup

# session_id is set once per process (SessionManager) and auto-injected into every log line
_session_id_ctx = contextvars.ContextVar("session_id", default="no-session")

def set_session_id(session_id: str) -> None:
    _session_id_ctx.set(session_id)

def get_session_id() -> str:
    """Public getter for the current session id. Reads the same
    contextvar the logging filter uses, so it stays correct even from a
    background thread that had contextvars.copy_context() propagated
    into it (see LLMEngine/workers/extraction_worker.py for the pattern this
    relies on)."""
    return _session_id_ctx.get()

class _SessionFilter(logging.Filter):
    def filter(self, record):
        record.session_id = _session_id_ctx.get()
        return True

_FORMAT = "%(asctime)s | %(session_id)s | %(levelname)-8s | %(name)s | %(message)s"
_formatter = logging.Formatter(_FORMAT)

def _build_root_handlers():

    # BUG FIX: encoding="utf-8" explicitly on every file handler.
    # Without this, these also default to cp1252 on Windows and would
    # crash on the exact same class of characters as the console handler —
    # just less visibly, since a file-write crash inside logging's own
    # error handling doesn't always surface the same way in the terminal.
    app_handler = RotatingFileHandler(os.path.join(LOG_DIR, "app.log"), maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    app_handler.setLevel(logging.INFO)
    app_handler.setFormatter(_formatter)

    error_handler = RotatingFileHandler(os.path.join(LOG_DIR, "errors.log"), maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    error_handler.setLevel(logging.WARNING)
    error_handler.setFormatter(_formatter)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(_formatter)

    for h in (app_handler, error_handler, console_handler):
        h.addFilter(_SessionFilter())
    return [app_handler, error_handler, console_handler]

class ProductionFilter(logging.Filter):
    """Suppress free-form messages and exception details in production logs."""
    def filter(self, record):
        # Existing messages can contain prompts, tool output or memories.
        record.msg = "Event from %s"
        record.args = (record.name,)
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


_configured = False

def configure_logging(level=logging.DEBUG):
    global _configured
    if _configured:
        return
    root = logging.getLogger()
    root.setLevel(level)
    production = os.getenv("SEVEN_LOG_MODE", "development").lower() == "production"
    for h in _build_root_handlers():
        if production:
            h.addFilter(ProductionFilter())
        root.addHandler(h)
    _configured = True

def attach_session_file_handler(session_id: str) -> RotatingFileHandler:
    """Call this from on_session_start. Adds a 3rd, per-session file."""
    date_str = datetime.now().strftime("%Y-%m-%d")
    path = os.path.join(SESSION_DIR, f"session_{session_id}_{date_str}.log")
    # BUG FIX: encoding="utf-8" here too — same reasoning as the two
    # handlers above.
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(_formatter)
    handler.addFilter(_SessionFilter())
    if os.getenv("SEVEN_LOG_MODE", "development").lower() == "production":
        handler.addFilter(ProductionFilter())
    logging.getLogger().addHandler(handler)
    return handler

def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)