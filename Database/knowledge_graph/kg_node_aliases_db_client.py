"""Alternative graph node names."""
from __future__ import annotations

from typing import Optional

import Database.local_db as local_db
from Database.knowledge_graph.kg_constants import utc_now, generate_id
from .kg_nodes_db_client import get_node_by_id
from .node_mapper import node_from_row
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)

def add_alias(node_id: str, alias: str) -> bool:
    """
    Add an alternative name for a node to the alias index.

    Aliases are stored lowercase regardless of input case so that all
    lookups via get_node_by_alias() are effectively case-insensitive
    without requiring SQLite COLLATE NOCASE (which can behave
    inconsistently with non-ASCII characters).

    Returns True on success, False if the alias already exists for this
    node (UNIQUE constraint) or on any other error. A duplicate alias is
    logged at DEBUG level — it is a common no-op during sleep batches,
    not an error.
    """
    if not node_id or not alias or not alias.strip():
        log.warning(
            "add_alias: called with empty node_id or alias — skipping."
        )
        return False

    normalised = alias.strip().lower()
    conn   = local_db.get_connection()
    new_id = generate_id()
    now    = utc_now()

    try:
        cur = conn.execute(
            """
            INSERT INTO kg_node_aliases (id, node_id, alias, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(node_id, alias) DO NOTHING
            """,
            (new_id, node_id, normalised, now),
        )
        conn.commit()
        if cur.rowcount == 0:
            return False
        log.debug(
            "add_alias: [%s] alias=%r added to node [%s].",
            new_id[:8], normalised, node_id[:8],
        )
        return True

    except Exception as e:
        conn.rollback()
        import sqlite3 as _sqlite3
        if isinstance(e, _sqlite3.IntegrityError):
            log.debug(
                "add_alias: alias=%r already exists for node [%s] — skipping.",
                normalised, node_id[:8],
            )
        else:
            log.error(
                "add_alias(node=%s, alias=%r) error: %s",
                node_id, alias, e, exc_info=True,
            )
        return False


def get_aliases_for_node(node_id: str) -> list[str]:
    """
    Return all aliases for a given node, sorted alphabetically.

    Used by Phase 3 retrieval to show the full name set for a node,
    and by the sleep pipeline to check whether a new alias already
    exists before calling add_alias.

    Returns [] on empty result or error.
    """
    if not node_id:
        return []
    conn = local_db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT alias FROM kg_node_aliases
            WHERE node_id = ?
            ORDER BY alias ASC
            """,
            (node_id,),
        ).fetchall()
        return [r["alias"] for r in rows]
    except Exception as e:
        log.error(
            "get_aliases_for_node(%s) error: %s", node_id, e, exc_info=True
        )
        return []


def get_node_by_alias(alias: str) -> Optional[dict]:
    """
    Exact alias lookup — returns the full node dict for the node that
    owns this alias, or None if no match.

    Lowercases the input before querying so callers don't need to
    normalise case themselves.

    When multiple nodes share the same alias (ambiguity), returns the
    one with the highest importance score. True ambiguity resolution
    (asking the LLM to choose) is the sleep pipeline's job — this
    function just gives the best single guess when a quick answer is
    needed.

    Uses idx_kg_aliases_alias — O(1).
    """
    if not alias or not alias.strip():
        log.warning("get_node_by_alias: called with empty alias — returning None.")
        return None

    normalised = alias.strip().lower()
    conn = local_db.get_connection()
    try:
        row = conn.execute(
            """
            SELECT n.id, n.name, n.type, n.heading, n.attributes,
                   n.importance, n.confidence, n.access_count,
                   n.traversal_count, n.created_at, n.updated_at
            FROM kg_node_aliases a
            JOIN kg_nodes n ON n.id = a.node_id
            WHERE a.alias = ?
            ORDER BY n.importance DESC
            LIMIT 1
            """,
            (normalised,),
        ).fetchone()

        if row is None:
            return None

        return node_from_row(row)

    except Exception as e:
        log.error(
            "get_node_by_alias(%r) error: %s", alias, e, exc_info=True
        )
        return None


def delete_alias(node_id: str, alias: str) -> bool:
    """
    Remove a specific alias from a node.

    Used when entity resolution determines that an alias was incorrectly
    assigned, or when a node is renamed and the old name should no longer
    resolve to it.

    Does NOT remove the canonical name from kg_nodes.name — that is
    done via update_node. This only removes an entry from kg_node_aliases.

    Returns True if exactly one row was deleted, False otherwise.
    """
    if not node_id or not alias or not alias.strip():
        log.warning("delete_alias: called with empty node_id or alias — skipping.")
        return False

    normalised = alias.strip().lower()
    conn = local_db.get_connection()
    try:
        cur = conn.execute(
            "DELETE FROM kg_node_aliases WHERE node_id = ? AND alias = ?",
            (node_id, normalised),
        )
        conn.commit()
        if cur.rowcount == 0:
            log.debug(
                "delete_alias: alias=%r not found for node [%s].",
                normalised, node_id[:8],
            )
            return False
        log.debug(
            "delete_alias: alias=%r removed from node [%s].",
            normalised, node_id[:8],
        )
        return True
    except Exception as e:
        conn.rollback()
        log.error(
            "delete_alias(%s, %r) error: %s", node_id, alias, e, exc_info=True
        )
        return False
