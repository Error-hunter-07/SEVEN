"""Coordinate archive retention and graph links in one SQLite transaction."""
import time
from Database import local_db
from Database.memory import episode_archive_db_client as records
from Database.knowledge_graph import kg_memory_nodes_db_client as links

RETENTION_DAYS = 30


def archive(sources, replacement):
    deadline = time.time() + RETENTION_DAYS * 86400
    with local_db.atomic_transaction():
        for source in sources:
            records.insert_archive(source, replacement, deadline)
            links.copy_memory_links(source, replacement)


def cleanup_candidates():
    return records.cleanup_candidates(time.time())
