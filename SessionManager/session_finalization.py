"""Resume the Chroma write and transactional graph handoff independently."""
import json
import uuid

from Database import local_db, active_sessions_db_client as sessions
from Database.knowledge_graph import kg_sleep_queue_client as graph
from MemoryManagement.episodic_memory import episodic_memory_store as episodes


def resume(session_id):
    row = local_db.get_connection().execute(
        "SELECT * FROM session_finalizations WHERE session_id=?", (session_id,)
    ).fetchone()
    if not row:
        return None
    payload = json.loads(row["payload"])
    episode = payload["episode"]
    episode_id = row["episode_id"]
    if row["stage"] == "finalizing":
        key = "ep_" + uuid.uuid5(uuid.NAMESPACE_URL, "seven/session/" + session_id).hex
        episode_id = episodes.insert_episode(episode_id=key, **episode)
        if not episode_id:
            return False
        with local_db.atomic_transaction() as conn:
            conn.execute("UPDATE session_finalizations SET stage='episode_saved', episode_id=? "
                         "WHERE session_id=?", (episode_id, session_id))

    with local_db.atomic_transaction() as conn:
        if not graph.enqueue_session(session_id=session_id, episodic_memory_id=episode_id,
                                     semantic_memory_ids=episode["related_semantic_memory_ids"],
                                     conversation_text=payload["text"]):
            raise RuntimeError("Graph handoff failed")
        if not sessions.close_session(session_id):
            raise RuntimeError("Could not retire session backup")
        conn.execute("DELETE FROM session_finalizations WHERE session_id=?", (session_id,))
    return True


def finalize(text, **episode):
    sid = episode["session_id"]
    with local_db.atomic_transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO session_finalizations(session_id,stage,payload) "
                     "VALUES (?, 'finalizing', ?)",
                     (sid, json.dumps({"episode": episode, "text": text})))
    return resume(sid)
