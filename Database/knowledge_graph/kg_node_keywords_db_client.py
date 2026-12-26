"""Graph keyword index operations."""
from __future__ import annotations
from KnowledgeGraph.keyword_extractor import extract_keywords


from typing import Optional

import Database.local_db as local_db
from Database.knowledge_graph.kg_constants import STOPWORDS, _now, _new_id
from Database.knowledge_graph.kg_nodes_db_client import get_node_by_id, _row_to_node
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)

def index_node_keywords(node_id: str, name: str, heading: str) -> int:
    """
    (Re)build the keyword index rows for a single node.

    Called internally by insert_node and update_node — never called
    directly by the sleep pipeline. Deletes all existing keywords for
    the node first (via delete_keywords_for_node) then re-inserts the
    freshly extracted set. This makes update_node safe: changing a
    node's name or heading automatically keeps the keyword index current.

    Returns the count of keyword rows successfully inserted.
    """
    delete_keywords_for_node(node_id)
    keywords = extract_keywords(name, heading)
    inserted = 0
    for kw in keywords:
        if add_keyword(node_id, kw):
            inserted += 1
    log.debug(
        "index_node_keywords: [%s] indexed %d keyword(s): %s",
        node_id[:8], inserted, keywords,
    )
    return inserted


def add_keyword(node_id: str, keyword: str) -> bool:
    """
    Add a single keyword index entry for a node.

    Typically called only by index_node_keywords (which is called
    internally by insert_node and update_node). Direct callers should
    have a good reason — adding arbitrary keywords to a node bypasses
    the stopword filter and deduplication that extract_keywords provides.

    Keyword is stored lowercase. Duplicate (node_id, keyword) pairs are
    silently ignored (UNIQUE constraint) — returns False for duplicates
    but does not log a warning since this is expected during rebuilds.
    """
    if not node_id or not keyword or not keyword.strip():
        return False

    normalised = keyword.strip().lower()
    if len(normalised) <= 1 or normalised in STOPWORDS:
        return False

    conn   = local_db.get_connection()
    new_id = _new_id()
    now    = _now()

    try:
        cur = conn.execute(
            """
            INSERT INTO kg_node_keywords (id, node_id, keyword, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(node_id, keyword) DO NOTHING
            """,
            (new_id, node_id, normalised, now),
        )
        conn.commit()
        return cur.rowcount > 0
    except Exception as e:
        conn.rollback()
        import sqlite3 as _sqlite3
        if not isinstance(e, _sqlite3.IntegrityError):
            log.error(
                "add_keyword(node=%s, kw=%r) error: %s",
                node_id, keyword, e, exc_info=True,
            )
        return False


def get_nodes_by_keyword(
    keyword: str,
    limit:   int = 20,
) -> list[dict]:
    """
    Return all nodes that have `keyword` in their keyword index,
    ordered by node importance DESC.

    The keyword is normalised (lowercased, stripped) before querying.
    Used as the third-priority candidate generation step after name and
    alias lookup both miss.

    For multi-word queries the caller should split the query into
    individual words and call this function once per word, then take
    the union or intersection of the result sets — this function only
    handles single-keyword lookups to keep each call O(k).

    Returns [] on empty result or error.
    """
    if not keyword or not keyword.strip():
        return []

    normalised = keyword.strip().lower()
    if normalised in STOPWORDS or len(normalised) <= 1:
        return []

    conn = local_db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT n.id, n.name, n.type, n.heading, n.attributes,
                   n.importance, n.confidence, n.access_count,
                   n.traversal_count, n.created_at, n.updated_at
            FROM kg_node_keywords k
            JOIN kg_nodes n ON n.id = k.node_id
            WHERE k.keyword = ?
            ORDER BY n.importance DESC
            LIMIT ?
            """,
            (normalised, int(limit)),
        ).fetchall()
        return [_row_to_node(r) for r in rows]
    except Exception as e:
        log.error(
            "get_nodes_by_keyword(%r) error: %s", keyword, e, exc_info=True
        )
        return []


def get_keywords_for_node(node_id: str) -> list[str]:
    """
    Return all keywords indexed for a given node, sorted alphabetically.

    Mainly used for debugging, auditing, and verifying that insert_node
    and update_node correctly populated the keyword index.
    """
    if not node_id:
        return []
    conn = local_db.get_connection()
    try:
        rows = conn.execute(
            """
            SELECT keyword FROM kg_node_keywords
            WHERE node_id = ?
            ORDER BY keyword ASC
            """,
            (node_id,),
        ).fetchall()
        return [r["keyword"] for r in rows]
    except Exception as e:
        log.error(
            "get_keywords_for_node(%s) error: %s", node_id, e, exc_info=True
        )
        return []


def delete_keywords_for_node(node_id: str) -> int:
    """
    Delete ALL keyword index entries for a node.

    Called internally by index_node_keywords before re-indexing, so
    that update_node (which changes name or heading) always results in a
    clean, current keyword set — no stale words from the old name linger.

    Returns the number of rows deleted (0 is valid — a new node has
    none yet). Returns -1 on error.
    """
    if not node_id:
        return 0
    conn = local_db.get_connection()
    try:
        cur = conn.execute(
            "DELETE FROM kg_node_keywords WHERE node_id = ?",
            (node_id,),
        )
        conn.commit()
        return cur.rowcount
    except Exception as e:
        conn.rollback()
        log.error(
            "delete_keywords_for_node(%s) error: %s", node_id, e, exc_info=True
        )
        return -1


# ===========================================================================
