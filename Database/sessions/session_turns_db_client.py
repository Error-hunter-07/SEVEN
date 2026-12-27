"""Turn rows share the session writer's transaction."""
from Database import local_db


def insert_turn(session_id, question, answer, turn_id=None):
    local_db.get_connection().execute("""INSERT INTO session_turns(session_id,number,question,answer,turn_id)
        SELECT session_id, turn_count, ?, ?, ? FROM active_sessions WHERE session_id=?""",
        (question, answer, turn_id, session_id))


def get_turns(session_id):
    return local_db.get_connection().execute(
        "SELECT number,question,answer FROM session_turns WHERE session_id=? ORDER BY number",
        (session_id,)).fetchall()


def delete_session_turns(session_id):
    local_db.get_connection().execute("DELETE FROM session_turns WHERE session_id=?", (session_id,))
