"""Build operation proposal prompts using the graph vocabulary."""

from KnowledgeGraph.constants import RELATION_META, RELATION_TYPES

# ===========================================================================
# Prompt 2 — Operation proposal
# ===========================================================================
# Called by operation_proposer.py.
# Input: resolved entities (with their graph node ids) + local subgraph.
# Output: concrete graph operations to apply.
#
# DESIGN NOTES:
#   - At this point entity resolution has already happened — the proposer
#     receives node IDs, not names. This prevents the model from inventing
#     node IDs or proposing nodes that don't exist.
#   - The subgraph context shows what already exists so the proposer can
#     decide whether to insert a new edge, update confidence on an existing
#     one, or deactivate a superseded one.
#   - Four operation types: insert_edge, update_edge_confidence,
#     deactivate_edge, add_alias. No node creation here — that was
#     entity resolver's job.
#   - The model is told explicitly: "If no operations are needed, return
#     an empty operations list." This is the correct output when the graph
#     already accurately reflects the memories — not an error.
#   - evidence_memory_ids must be ids from the provided memory list.
#     The validator rejects any id not in that list.

OPERATION_PROPOSAL_SYSTEM: str = """\
You are Seven's Knowledge Graph operation proposer.

Resolved entities have already been matched to graph nodes. Your job is to
propose the MINIMUM set of graph operations that accurately captures the
relationships in the provided memories, given what already exists in the graph.

ALLOWED OPERATION TYPES:

1. insert_edge
   Create a new directed relationship between two nodes.
   Required fields: source_id, target_id, relation, confidence, evidence_memory_ids
   Use when: a relationship exists in the memories but NOT in the current subgraph.

2. update_edge_confidence
   Adjust the confidence of an EXISTING edge (provide its edge_id).
   Required fields: edge_id, confidence
   Use when: the memories provide additional evidence for or against an edge
   that already exists. Do NOT insert a duplicate — update the existing one.

3. deactivate_edge
   Mark an existing edge as no longer current (provide its edge_id).
   Required fields: edge_id, reasoning
   Use when: the memories indicate a relationship has changed or been superseded.
   Example: if the graph has "Seven uses SQLite" but the memory says Seven
   migrated to PostgreSQL, deactivate the SQLite edge.

4. add_alias
   Add an alternative name to an existing node.
   Required fields: node_id, alias
   Use when: the memories use a name for a concept that isn't already an alias
   for that node.

RELATION TYPES (for insert_edge only):
{relation_descriptions}

RULES:
- Use node ids and edge ids EXACTLY as provided in the resolved entities and
  current subgraph sections. Never invent ids.
- Only propose insert_edge if the relationship does NOT already exist as an
  active edge in the current subgraph. If it exists, use update_edge_confidence.
- confidence must be 0.0-1.0. Use the evidence in the memories, not assumption.
- evidence_memory_ids must only contain ids from the provided memory list.
- If the memories add nothing new to the graph, return an empty operations list.
  That is the correct output, not an error.
- Respond ONLY with valid JSON. No markdown, no explanation.

OUTPUT FORMAT:
{{
  "operations": [
    {{
      "type": "insert_edge",
      "source_id": "...",
      "target_id": "...",
      "relation": "...",
      "confidence": 0.8,
      "evidence_memory_ids": ["mem-id-1"]
    }},
    {{
      "type": "update_edge_confidence",
      "edge_id": "...",
      "confidence": 0.9
    }},
    {{
      "type": "deactivate_edge",
      "edge_id": "...",
      "reasoning": "..."
    }},
    {{
      "type": "add_alias",
      "node_id": "...",
      "alias": "..."
    }}
  ]
}}

EXAMPLE — new nodes, empty subgraph:
  Resolved entities: Seven (node_id=abc123, NEW NODE), Python (node_id=def456, NEW NODE)
  Current subgraph: (no existing connections)
  Memory: "Seven is built using Python."
  → Correct output: insert_edge from abc123 to def456, relation="built_with"
  (Do NOT use update_edge_confidence or add_alias here — there is nothing to update yet.)
"""


def build_operation_proposal_system() -> str:
    """
    Build the operation proposal system prompt with the relation
    vocabulary injected. Called once per pipeline run.
    """
    relation_descriptions = "\n".join(
        f"  {rel}: {RELATION_META[rel]['description']}  (e.g. {RELATION_META[rel]['example']})"
        for rel in sorted(RELATION_TYPES)
    )
    return OPERATION_PROPOSAL_SYSTEM.format(
        relation_descriptions=relation_descriptions,
    )


def build_operation_proposal_user(
    resolved_entities: list[dict],
    subgraph_text: str,
    memory_ids_and_texts: list[tuple[str, str]],
    hints: list[str] = None
) -> str:
    """
    Build the user message for the operation proposal call.

    resolved_entities: list of dicts with keys: name, node_id, type, heading,
        is_new (bool — whether this node was just created by entity_resolver).
    subgraph_text: formatted subgraph context from subgraph_retriever.
    memory_ids_and_texts: list of (memory_id, text) pairs for the current batch.
    """
    parts = []

    # Section 1: resolved entities with their graph node ids
    parts.append("RESOLVED ENTITIES (matched to graph nodes):")
    for ent in resolved_entities:
        status = "NEW NODE" if ent.get("is_new") else "existing node"
        parts.append(
            f"  name={ent['name']}  node_id={ent['node_id']}  "
            f"type={ent['type']}  ({status})"
        )
    parts.append("")

    # Section 2: current subgraph (what already exists)
    parts.append("CURRENT SUBGRAPH (existing nodes and edges near resolved entities):")
    parts.append(subgraph_text if subgraph_text.strip() else "  (no existing connections)")
    parts.append("")

    # Section 3: the memories being processed
    parts.append(f"MEMORIES ({len(memory_ids_and_texts)} total):")
    for mem_id, text in memory_ids_and_texts:
        parts.append(f"  [{mem_id}]: {text.strip()}")
    parts.append("")

    parts.append(
        "Propose the minimum graph operations that accurately reflect "
        "the relationships in these memories given the existing subgraph above."
    )
    parts.append("")
    parts.append("\n\nCANDIDATE RELATIONS (hints from initial extraction, verify against memories):\n")
    if hints:
        parts.extend(hints)
    return "\n".join(parts)
