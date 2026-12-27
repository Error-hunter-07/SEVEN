"""Archive records and the graph-aware cleanup eligibility query."""
from Database import local_db


def insert_archive(source, replacement, deadline):
    local_db.get_connection().execute("INSERT INTO episode_archive VALUES (?, ?, ?)",
                                      (source, replacement, deadline))


def archived_ids():
    return {row[0] for row in local_db.get_connection().execute(
        "SELECT episode_id FROM episode_archive")}


def cleanup_candidates(now):
    """Retain graph evidence and queued episodes even after the retention window."""
    return local_db.get_connection().execute("""
        SELECT episode_id, replacement FROM episode_archive a WHERE eligible_after<=?
        AND NOT EXISTS (SELECT 1 FROM kg_memory_nodes WHERE memory_id=a.episode_id)
        AND NOT EXISTS (SELECT 1 FROM kg_sleep_queue WHERE episodic_memory_id=a.episode_id)
        AND NOT EXISTS (SELECT 1 FROM kg_edges, json_each(evidence_memory_ids)
                        WHERE json_each.value=a.episode_id)
    """, (now,)).fetchall()
