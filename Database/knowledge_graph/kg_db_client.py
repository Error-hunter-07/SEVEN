"""Public facade for consumers that need multiple graph clients."""
# Node CRUD
from Database.knowledge_graph.kg_nodes_db_client import (          # noqa: F401
    insert_node,
    get_node_by_id,
    get_node_by_name,
    get_nodes_by_type,
    update_node,
    delete_node,
    increment_access_count,
    increment_traversal_count,
    search_nodes_by_name_prefix,
)

# Alias + keyword index
from Database.knowledge_graph.kg_node_aliases_db_client import (         # noqa: F401
    add_alias,
    get_aliases_for_node,
    get_node_by_alias,
    delete_alias,
)
from Database.knowledge_graph.kg_node_keywords_db_client import (
    add_keyword,
    get_nodes_by_keyword,
    get_keywords_for_node,
    delete_keywords_for_node,
)

# Edge CRUD
from Database.knowledge_graph.kg_edges_db_client import (          # noqa: F401
    insert_edge,
    get_edge_by_id,
    get_edges_from,
    get_edges_to,
    get_edge_between,
    update_edge_confidence,
    add_evidence_to_edge,
    deactivate_edge,
    reactivate_edge,
    delete_edge,
    RELATION_TYPES,
)

# Memory-node links + graph log
from Database.knowledge_graph.kg_memory_nodes_db_client import (          # noqa: F401
    link_memory_to_node,
    memory_link_exists,
    get_memory_links_for_node,
    get_nodes_for_memory,
    unlink_memory_from_node,
    get_unprocessed_memory_ids,
)
from Database.knowledge_graph.kg_graph_logs_db_client import (
    log_graph_operation,
    get_log_entries_for_entity,
    get_recent_log_entries,
    get_log_entry_count,
)

# Shared constants
from Database.knowledge_graph.kg_constants import (            # noqa: F401
    NODE_TYPES,
    RELATION_TYPES,  # re-exported for convenience
)
