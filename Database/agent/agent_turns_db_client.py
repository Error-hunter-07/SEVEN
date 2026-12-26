"""SQLite operations for agent_turns."""
from Database.agent import tool_executions_db_client as executions
import time
import uuid

from Database import local_db


def create_turn(session_id, query):
    turn_id = uuid.uuid4().hex
    with local_db.join_transaction() as conn:
        conn.execute("INSERT INTO agent_turns VALUES (?, ?, ?, 'running', ?)",
                     (turn_id, session_id, query, time.time()))
    return turn_id


def update_turn_status(turn_id, status):
    with local_db.join_transaction() as conn:
        conn.execute("UPDATE agent_turns SET status=? WHERE id=?", (status, turn_id))
        if status == "completed":
            conn.execute("UPDATE agent_turns SET query='' WHERE id=?", (turn_id,))
            executions.clear_arguments(turn_id)


def get_interrupted_turn(turn_id=None, session_id=None):
    return local_db.get_connection().execute("""
        SELECT * FROM agent_turns t WHERE status IN ('partial','running')
        AND (? IS NULL OR t.session_id=?) AND (? IS NULL OR t.id=?) AND EXISTS
        (SELECT 1 FROM tool_executions WHERE turn_id=t.id)
        ORDER BY created DESC LIMIT 1""", (session_id, session_id, turn_id, turn_id)).fetchone()


def get_turn_query(turn_id):
    return local_db.get_connection().execute(
        "SELECT query FROM agent_turns WHERE id=?", (turn_id,)).fetchone()[0]
