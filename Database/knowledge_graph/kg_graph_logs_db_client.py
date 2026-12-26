"""Graph operation audit log."""
from __future__ import annotations

import json
from typing import Optional

import Database.local_db as local_db
from Database.knowledge_graph.kg_constants import utc_now, generate_id
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)

def _row_to_log_entry(row) -> dict:
    """
    Convert a sqlite3.Row from kg_graph_logs into a plain dict.

    LOG ENTRY DICT SHAPE:
      {
        "id":          str,
        "operation":   str,   # insert_node | insert_edge | update_node | …
        "entity_type": str,   # 'node' | 'edge' | 'alias' | 'keyword' | 'memory_link'
        "entity_id":   str,
        "details":     dict,  # decoded from JSON
        "source":      str,   # 'sleep_pipeline' | 'manual' | 'validator' | 'migration'
        "created_at":  str,
      }
    """
    try:
        details = json.loads(row["details"]) if row["details"] else {}
    except (json.JSONDecodeError, TypeError):
        details = {}

    return {
        "id":          row["id"],
        "operation":   row["operation"],
        "entity_type": row["entity_type"],
        "entity_id":   row["entity_id"],
        "details":     details,
        "source":      row["source"],
        "created_at":  row["created_at"],
    }


LOG_OPERATIONS = frozenset({
    "insert_node",
    "update_node",
    "delete_node",
    "insert_edge",
    "update_edge",
    "deactivate_edge",
    "reactivate_edge",
    "delete_edge",
    "add_alias",
    "delete_alias",
    "link_memory",
    "unlink_memory",
    "merge_node",
})


def log_graph_operation(
    operation:   str,
    entity_type: str,
    entity_id:   str,
    details:     dict          = None,
    source:      str           = "sleep_pipeline",
) -> Optional[str]:
    """
    Append a record to the kg_graph_logs audit trail.

    MUST be called BEFORE the actual mutation is applied — this is the
    contract between log_graph_operation and the graph_updater (Phase 2).
    If the mutation fails after the log entry is written, the log still
    reflects the intent, which is useful for debugging.

    operation must be one of LOG_OPERATIONS. If not, the entry is still
    written but a WARNING is logged — unrecognised operations are not
    rejected because a strict enum would require a migration every time
    Phase 2 adds a new operation type.

    details should contain the full before/after state or the parameters
    used, encoded as a plain dict (will be JSON-serialised). Keep it
    human-readable: future debugging depends on these entries being
    interpretable without running code.

    Returns the new log entry UUID on success, None on failure.
    The log is append-only — there is no delete_log_entry() function.
    """
    if not operation or not entity_type or not entity_id:
        log.warning(
            "log_graph_operation: missing required field(s) — skipping."
        )
        return None

    if operation not in LOG_OPERATIONS:
        log.warning(
            "log_graph_operation: operation=%r not in LOG_OPERATIONS — "
            "logging anyway but consider adding it to the set.",
            operation,
        )

    conn   = local_db.get_connection()
    new_id = generate_id()
    now    = utc_now()

    try:
        conn.execute(
            """
            INSERT INTO kg_graph_logs
                (id, operation, entity_type, entity_id, details, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id,
                operation,
                entity_type,
                entity_id,
                json.dumps(details or {}),
                source,
                now,
            ),
        )
        conn.commit()
        log.debug(
            "log_graph_operation: [%s] %s %s entity=[%s] source=%s.",
            new_id[:8], operation, entity_type, entity_id[:8], source,
        )
        return new_id

    except Exception as e:
        conn.rollback()
        log.error(
            "log_graph_operation(%s, %s) error: %s",
            operation, entity_id, e, exc_info=True,
        )
        return None


def get_log_entries_for_entity(
    entity_id: str,
    limit:     int = 50,
) -> list[dict]:
    """
    Return all log entries for a specific node or edge, newest first.

    Used to answer "what happened to this node?" — shows the full
    operation history in reverse chronological order.

    Uses idx_kg_logs_entity_id — O(log n).
    Returns [] on empty result or error.
    """
    if not entity_id:
        return []

    conn = local_db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, operation, entity_type, entity_id,
                   details, source, created_at
            FROM kg_graph_logs
            WHERE entity_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (entity_id, int(limit)),
        ).fetchall()
        return [_row_to_log_entry(r) for r in rows]
    except Exception as e:
        log.error(
            "get_log_entries_for_entity(%s) error: %s", entity_id, e, exc_info=True
        )
        return []


def get_recent_log_entries(
    limit:      int            = 100,
    operation:  Optional[str]  = None,
    source:     Optional[str]  = None,
) -> list[dict]:
    """
    Return the most recent log entries across all entities, newest first.

    Optional filters:
      operation='insert_node' — only entries for that operation type.
      source='sleep_pipeline' — only entries from that source.

    Used by the sleep pipeline to review what the last batch did, and
    by a future "undo last sleep batch" command that replays these
    entries in reverse.

    Returns [] on empty result or error.
    """
    conn = local_db.get_connection()

    conditions = []
    params: list = []

    if operation:
        conditions.append("operation = ?")
        params.append(operation)
    if source:
        conditions.append("source = ?")
        params.append(source)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.append(int(limit))

    try:
        rows = conn.execute(
            f"""
            SELECT id, operation, entity_type, entity_id,
                   details, source, created_at
            FROM kg_graph_logs
            {where}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [_row_to_log_entry(r) for r in rows]
    except Exception as e:
        log.error("get_recent_log_entries error: %s", e, exc_info=True)
        return []


def get_log_entry_count() -> int:
    """
    Return the total number of log entries. Used for monitoring and
    to decide when to archive old entries (future feature).
    Returns -1 on error.
    """
    conn = local_db.get_connection()
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM kg_graph_logs"
        ).fetchone()[0]
    except Exception as e:
        log.error("get_log_entry_count error: %s", e, exc_info=True)
        return -1
