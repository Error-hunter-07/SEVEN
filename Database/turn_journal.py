"""Durable turn identities and write receipts shared by CLI and executor."""
import json
import time
import uuid

from Database import local_db


def begin(session_id, query):
    turn_id = uuid.uuid4().hex
    with local_db.atomic_transaction() as conn:
        conn.execute("INSERT INTO agent_turns VALUES (?, ?, ?, 'running', ?)",
                     (turn_id, session_id, query, time.time()))
    return turn_id


def finish(turn_id, status):
    with local_db.atomic_transaction() as conn:
        conn.execute("UPDATE agent_turns SET status=? WHERE id=?", (status, turn_id))
        if status == "completed":
            conn.execute("UPDATE agent_turns SET query='' WHERE id=?", (turn_id,))
            conn.execute("UPDATE tool_executions SET arguments='{}' WHERE turn_id=?", (turn_id,))


def interrupted(turn_id=None):
    return local_db.get_connection().execute("""
        SELECT * FROM agent_turns t WHERE status IN ('partial','running')
        AND (? IS NULL OR t.id=?) AND EXISTS
        (SELECT 1 FROM tool_executions WHERE turn_id=t.id)
        ORDER BY created DESC LIMIT 1""", (turn_id, turn_id)).fetchone()


def actions(turn_id):
    return local_db.get_connection().execute(
        "SELECT * FROM tool_executions WHERE turn_id=? ORDER BY created", (turn_id,)).fetchall()


def claim(turn_id, name, arguments):
    encoded = json.dumps(arguments, sort_keys=True, allow_nan=False)
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"{turn_id}/{name}/{encoded}").hex
    with local_db.atomic_transaction() as conn:
        previous = conn.execute("SELECT * FROM tool_executions WHERE id=?", (key,)).fetchone()
        if not previous:
            conn.execute("INSERT INTO tool_executions VALUES (?, ?, ?, ?, 'pending', NULL, ?)",
                         (key, turn_id, name, encoded, time.time()))
        elif previous["status"] != "pending":
            return key, previous
    with local_db.atomic_transaction() as conn:
        updated = conn.execute("UPDATE tool_executions SET status='running' "
                               "WHERE id=? AND status='pending'", (key,))
        if not updated.rowcount:
            return key, conn.execute("SELECT * FROM tool_executions WHERE id=?", (key,)).fetchone()
    return key, None


def record(conn, key, status, result):
    conn.execute("UPDATE tool_executions SET status=?, result=? WHERE id=?", (status, result, key))


def query_for(turn_id):
    return local_db.get_connection().execute(
        "SELECT query FROM agent_turns WHERE id=?", (turn_id,)).fetchone()[0]
