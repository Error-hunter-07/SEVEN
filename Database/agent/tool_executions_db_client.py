"""SQLite operations for tool_executions."""
import json
import time
import uuid

from Database import local_db


def get_tool_executions(turn_id):
    return local_db.get_connection().execute(
        "SELECT * FROM tool_executions WHERE turn_id=? ORDER BY created", (turn_id,)).fetchall()


def claim_tool_execution(turn_id, name, arguments):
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


def save_execution_result(key, status, result):
    local_db.get_connection().execute("UPDATE tool_executions SET status=?, result=? WHERE id=?", (status, result, key))


def clear_arguments(turn_id):
    local_db.get_connection().execute("UPDATE tool_executions SET arguments='{}' WHERE turn_id=?", (turn_id,))
