"""Archive verified merge sources atomically while preserving graph evidence."""
import time
from Database import local_db

RETENTION_DAYS = 30


def archived_ids():
    return {row[0] for row in local_db.get_connection().execute(
        "SELECT episode_id FROM episode_archive")}


def archive(sources, replacement):
    deadline = time.time() + RETENTION_DAYS * 86400
    with local_db.atomic_transaction() as conn:
        for source in sources:
            conn.execute("INSERT INTO episode_archive VALUES (?, ?, ?)",
                         (source, replacement, deadline))
            # Keep original links for historical evidence and expose the replacement too.
            conn.execute("""INSERT OR IGNORE INTO kg_memory_nodes
                SELECT lower(hex(randomblob(16))), node_id, ?, memory_type, relevance, created_at
                FROM kg_memory_nodes WHERE memory_id=?""", (replacement, source))


def cleanup_candidates():
    """Retain graph evidence and queued episodes even after the retention window."""
    return local_db.get_connection().execute("""
        SELECT episode_id, replacement FROM episode_archive a WHERE eligible_after<=?
        AND NOT EXISTS (SELECT 1 FROM kg_memory_nodes WHERE memory_id=a.episode_id)
        AND NOT EXISTS (SELECT 1 FROM kg_sleep_queue WHERE episodic_memory_id=a.episode_id)
        AND NOT EXISTS (SELECT 1 FROM kg_edges, json_each(evidence_memory_ids)
                        WHERE json_each.value=a.episode_id)
    """, (time.time(),)).fetchall()
