"""
Database/chroma_db.py

Initializes and owns the two ChromaDB collections used by the app:
  - semantic_memory: atomized user facts (importance, category, polarity)
  - episodic_memory: session summaries (title, summary, key topics)

Both collections use sentence-transformers/all-MiniLM-L6-v2 embeddings
with cosine distance, persisted to data/chroma/.

Startup is gated by a threading.Event (_chroma_ready) so the first query
blocks until init completes. Init runs on a daemon thread to avoid blocking
the main thread during the ~10s model load on first run.

First-run handling: if the embedding model is not yet cached locally,
the offline load will fail. _make_chroma_client() catches this, temporarily
lifts HF_HUB_OFFLINE, downloads the model, then re-enables offline mode
so all subsequent startups are instant.
"""

import os
import logging

from VectorDBClient.chroma_client import ChromaClient
import threading
from GlobalHelpers.logger import get_logger
from GlobalHelpers.config import settings

log = get_logger(__name__)

semantic_memory_db = None
episodic_memory_db = None
_chroma_ready = threading.Event()


def _make_chroma_client(collection_name: str) -> ChromaClient:
    # Keep device and download policy local to the embedding model. Mutating
    # CUDA or offline variables here would affect inference subprocesses too.
    from huggingface_hub import snapshot_download
    model = settings.default_embedding_model
    allow_download = os.getenv("SEVEN_ALLOW_MODEL_DOWNLOAD", "0") == "1"
    if not os.path.isdir(model):
        # Resolve the cache explicitly before importing the embedding model.
        # This keeps model downloads opt-in and avoids process-wide settings.
        cache = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".cache", "st")
        model = snapshot_download(repo_id=model, cache_dir=cache, local_files_only=not allow_download)
    return ChromaClient(
        collection_name=collection_name,
        persist_dir=settings.default_persist_dir,
        embedding_model=model,
        distance_fn="cosine",
        local_files_only=not allow_download,
    )


def _init_chroma():
    """
    Initializes BOTH collections in one thread, gated by one readiness
    event. They share init because the app isn't meaningfully usable
    until both are up anyway — no benefit to tracking their readiness
    separately, and one shared event keeps callers simple.
    """
    global semantic_memory_db, episodic_memory_db
    try:
        semantic_memory_db = _make_chroma_client("semantic_memory")
        episodic_memory_db = _make_chroma_client("episodic_memory")
    except Exception as e:
        log.critical("FATAL: Could not initialise ChromaDB: %s", e, exc_info=True)
    finally:
        _chroma_ready.set()  # always signal, even on failure


_init_lock = threading.Lock()
_init_thread = None


def start():
    """Start embedding initialization once, never as an import side effect."""
    global _init_thread
    with _init_lock:
        if _init_thread is None:
            _configure_embeddings()
            _init_thread = threading.Thread(target=_init_chroma, daemon=True, name="ChromaInit")
            _init_thread.start()


def _configure_embeddings():
    # Chroma telemetry and model cache configuration do not require changing
    # GPU visibility. The embedding function explicitly selects CPU.
    os.environ["ANONYMIZED_TELEMETRY"] = "FALSE"
    os.environ["CHROMA_ANONYMIZED_TELEMETRY"] = "FALSE"


def wait_for_chroma(timeout: float = 120.0) -> bool:
    """
    Block until both ChromaDB collections are ready. Call this before
    the first query, not at import time. Returns True if ready, False
    if timed out.
    """
    return (_chroma_ready.wait(timeout=timeout) and semantic_memory_db is not None
            and episodic_memory_db is not None)