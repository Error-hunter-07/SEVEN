"""Store generated job results for deterministic replay."""
import json
from Database import local_db


def get_result(job_id):
    row = local_db.get_connection().execute(
        "SELECT result FROM job_results WHERE job_id=?", (job_id,)
    ).fetchone()
    return json.loads(row[0]) if row else None


def save_result(job_id, result):
    conn = local_db.get_connection()
    with conn:
        conn.execute("INSERT OR IGNORE INTO job_results(job_id,result) VALUES (?,?)",
                     (job_id, json.dumps(result)))
    return get_result(job_id)
