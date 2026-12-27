"""Decode node rows shared by node, alias, keyword and memory link queries."""
import json
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


def node_from_row(row) -> dict:
    """
    Convert a sqlite3.Row from kg_nodes into a plain dict.

    Always decodes the JSON `attributes` column so callers never need to
    call json.loads themselves. Falls back to {} on malformed JSON rather
    than raising — a corrupt attributes field should not make the whole
    node unreadable.
    """
    try:
        attributes = json.loads(row["attributes"]) if row["attributes"] else {}
    except (json.JSONDecodeError, TypeError):
        log.warning(
            "node_from_row: failed to decode attributes for node id=%s — defaulting to {}.",
            row["id"],
        )
        attributes = {}

    return {
        "id":              row["id"],
        "name":            row["name"],
        "type":            row["type"],
        "heading":         row["heading"],
        "attributes":      attributes,
        "importance":      row["importance"],
        "confidence":      row["confidence"],
        "access_count":    row["access_count"],
        "traversal_count": row["traversal_count"],
        "created_at":      row["created_at"],
        "updated_at":      row["updated_at"],
    }
