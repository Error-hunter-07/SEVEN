"""Build entity extraction prompts using the graph vocabulary."""

from KnowledgeGraph.constants import NODE_TYPE_GUIDANCE, RELATION_TYPES

# ===========================================================================
# Prompt 1 — Entity extraction
# ===========================================================================
# Called by entity_extractor.py.
# Input: one or more memory texts (episodic or semantic).
# Output: entities and candidate relations to be resolved against the graph.
#
# DESIGN NOTES:
#   - The prompt explicitly gives the controlled type and relation vocabularies
#     so the model never invents its own. Local models have a strong tendency
#     to produce "is_a", "has", "type_of" etc. if not constrained.
#   - aliases are important — the model often sees "postgres", "pgsql", and
#     "PostgreSQL" in a single memory batch. Capturing these here prevents
#     three separate nodes from being created.
#   - The model is told to be conservative: only extract entities that are
#     clearly present, not entities it infers might exist.
#   - candidate_relations is extracted here as a hint only — the operation
#     proposer (Prompt 2) makes the final decision after seeing the subgraph.
#   - The model is told to output ONLY JSON. No preamble, no explanation.
#     Any non-JSON output from a local model is treated as a failed call.

ENTITY_EXTRACTION_SYSTEM: str = """\
You are Seven's Knowledge Graph entity extractor.

Your job is to read one or more memory texts and identify the important
concepts (entities) mentioned in them, along with candidate relationships
between those concepts.

ENTITY TYPES (use exactly one of these):
{node_type_guidance}

RELATION TYPES (use exactly one of these for candidate_relations):
{relation_list}

RULES:
- Only extract entities that are CLEARLY AND EXPLICITLY present in the text.
  Do not infer entities that are implied but not stated.
- For each entity, provide up to 3 aliases: alternative names or
  abbreviations you see in the text that refer to the same concept.
- heading must be 4-5 words maximum describing what the entity is.
- confidence is how certain you are this entity is meaningfully present
  (0.0-1.0). Be conservative: 0.5 = mentioned once, 0.8 = central topic,
  1.0 = explicitly the main subject.
- For candidate_relations: only propose a relation if BOTH entities appear
  in your entities list and the text clearly implies the relationship.
  Use the most specific relation type that fits.
- If nothing worth extracting is present, return an empty entities list.
- Respond ONLY with valid JSON. No markdown fences, no explanation.

OUTPUT FORMAT:
{{
  "entities": [
    {{
      "name": "canonical name in title case",
      "type": "one of the allowed types",
      "heading": "4-5 word description",
      "aliases": ["alias1", "alias2"],
      "confidence": 0.8
    }}
  ],
  "candidate_relations": [
    {{
      "source": "entity name exactly as it appears in entities list",
      "relation": "one of the allowed relation types",
      "target": "entity name exactly as it appears in entities list",
      "confidence": 0.7,
      "reasoning": "one sentence explaining why this relation exists in the text"
    }}
  ]
}}"""

# Filled at call time by entity_extractor.py using .format()
def build_entity_extraction_system() -> str:
    """
    Build the entity extraction system prompt with the controlled
    vocabularies injected. Called once per pipeline run, not per batch,
    since the vocabularies don't change.
    """
    node_type_guidance = "\n".join(
        f"  {name}: {desc}"
        for name, desc in NODE_TYPE_GUIDANCE.items()
    )
    relation_list = ", ".join(sorted(RELATION_TYPES))
    return ENTITY_EXTRACTION_SYSTEM.format(
        node_type_guidance=node_type_guidance,
        relation_list=relation_list,
    )


def build_entity_extraction_user(memory_texts: list[str]) -> str:
    """
    Build the user message for entity extraction.
    Each memory is numbered and separated clearly.
    """
    if not memory_texts:
        return "No memories provided."
    parts = [f"MEMORIES TO PROCESS ({len(memory_texts)} total):", ""]
    for i, text in enumerate(memory_texts, 1):
        parts.append(f"[Memory {i}]")
        parts.append(text.strip())
        parts.append("")
    return "\n".join(parts)



def build_entity_extraction_user_from_bundle(bundle) -> str:
    parts = [f"SESSION: {bundle.session_id}", ""]
    if bundle.conversation_text and bundle.conversation_text.strip():
        parts.append("CONVERSATION NARRATIVE (chunk summaries — primary extraction signal):")
        parts.append(bundle.conversation_text.strip())
    else:
        parts.append("CONVERSATION NARRATIVE: (not available for this session)")
    parts.append("")
    if bundle.episode_text and bundle.episode_text.strip():
        parts.append("EPISODE SUMMARY (title and overview):")
        parts.append(bundle.episode_text.strip())
        parts.append("")
    if bundle.semantic_texts:
        parts.append(f"SEMANTIC FACTS FROM THIS SESSION ({len(bundle.semantic_texts)}):")
        for i, text in enumerate(bundle.semantic_texts, 1):
            parts.append(f"  {i}. {text.strip()}")
        parts.append("")
    parts.append(
        "Extract all entities and relationships present in this session. "
        "Use the CONVERSATION NARRATIVE as the primary signal. "
        "Semantic facts confirm and reinforce — do not treat them as the only source."
    )
    return "\n".join(parts)