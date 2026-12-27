"""Durable decisions for replay across SQLite and Chroma."""
import json
from Database import local_db


def get(key):
    row = local_db.get_connection().execute(
        "SELECT * FROM semantic_write_operations WHERE operation_id=?", (key,)
    ).fetchone()
    return dict(row, plan=json.loads(row["plan"])) if row else None


def prepare(key, target, plan):
    with local_db.atomic_transaction() as conn:
        conn.execute("""INSERT OR IGNORE INTO semantic_write_operations
            (operation_id,memory_id,plan) VALUES (?,?,?)""",
            (key, target, json.dumps(plan, allow_nan=False)))
    return get(key)


def complete(key):
    with local_db.atomic_transaction() as conn:
        conn.execute("""UPDATE semantic_write_operations SET status='done',
            updated_at=CURRENT_TIMESTAMP, plan='{}' WHERE operation_id=?""", (key,))


def pending():
    return [get(r[0]) for r in local_db.get_connection().execute(
        "SELECT operation_id FROM semantic_write_operations WHERE status='pending' ORDER BY rowid")]
