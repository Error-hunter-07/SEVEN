"""Persist the finalization request before crossing into Chroma."""
import json

from Database import local_db


def get_finalization(session_id):
    row = local_db.get_connection().execute(
        "SELECT * FROM session_finalizations WHERE session_id=?", (session_id,)
    ).fetchone()
    return {**row, "payload": json.loads(row["payload"])} if row else None


def create_finalization(session_id, episode, text):
    with local_db.atomic_transaction() as conn:
        conn.execute("INSERT OR IGNORE INTO session_finalizations(session_id,stage,payload) "
                     "VALUES (?, 'finalizing', ?)",
                     (session_id, json.dumps({"episode": episode, "text": text})))


def mark_episode_saved(session_id, episode_id):
    with local_db.atomic_transaction() as conn:
        conn.execute("UPDATE session_finalizations SET stage='episode_saved', episode_id=? "
                     "WHERE session_id=?", (episode_id, session_id))


def delete_finalization(session_id):
    local_db.get_connection().execute("DELETE FROM session_finalizations WHERE session_id=?", (session_id,))
