"""Resume the Chroma write and transactional graph handoff independently."""
from Database.sessions import session_finalizations_db_client as finalizations
import uuid

from Database import local_db
from Database.sessions import active_sessions_db_client as sessions
from Database.knowledge_graph import kg_sleep_queue_db_client as graph
from MemoryManagement.episodic_memory import episodic_memory_store as episodes


def resume_finalization(session_id):
    row = finalizations.get_finalization(session_id)
    if not row:
        return None
    payload = row["payload"]
    episode = payload["episode"]
    episode_id = row["episode_id"]
    if row["stage"] == "finalizing":
        key = "ep_" + uuid.uuid5(uuid.NAMESPACE_URL, "seven/session/" + session_id).hex
        episode_id = episodes.insert_episode(episode_id=key, **episode)
        if not episode_id:
            return False
        finalizations.mark_episode_saved(session_id, episode_id)

    with local_db.atomic_transaction():
        if not graph.enqueue_session(session_id=session_id, episodic_memory_id=episode_id,
                                     semantic_memory_ids=episode["related_semantic_memory_ids"],
                                     conversation_text=payload["text"]):
            raise RuntimeError("Graph handoff failed")
        if not sessions.close_session(session_id):
            raise RuntimeError("Could not retire session backup")
        from Database.jobs import durable_jobs_db_client
        durable_jobs_db_client.retire_failed_chunks(session_id)
        finalizations.delete_finalization(session_id)
    return True


def finalize_session(text, **episode):
    session_id = episode["session_id"]
    finalizations.create_finalization(session_id, episode, text)
    return resume_finalization(session_id)
