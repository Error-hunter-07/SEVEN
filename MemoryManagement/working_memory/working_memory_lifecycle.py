"""
MemoryManagement/working_memory/working_memory_lifecycle.py

Deletes expired working_memory rows so the SQLite file doesn't grow
forever. Filtering expired rows out of reads (see
Database/memory/working_memory_db_client.py) keeps them from being surfaced to
the LLM, but doesn't reclaim disk space — this is the part that
actually removes them.

Mirrors MemoryManagement/semantic_memory/semantic_memory_lifecycle.py's pattern
(same folder shape, same "run once at startup on a background thread"
approach), just for working memory's TTL-based expiry instead of
semantic memory's importance-based decay/prune. Can also be called from
a future "recharge" session as part of general maintenance.
"""

from datetime import datetime, timezone

from Database.memory import working_memory_db_client


def prune_expired_working_memory() -> int:
    return working_memory_db_client.delete_expired(datetime.now(timezone.utc).isoformat())


def start() -> None:
    """Call once at process startup, alongside the existing semantic
    memory lifecycle start (see Runtime/application.py's bootstrap block)."""
    prune_expired_working_memory()