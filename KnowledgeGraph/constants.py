"""
KnowledgeGraph/constants.py

All configuration for the Knowledge Graph sleep pipeline in one place.

WHAT LIVES HERE vs Database/knowledge_graph/kg_constants.py:
  Database/knowledge_graph/kg_constants.py — DB-layer constants: NODE_TYPES, RELATION_TYPES,
      _STOPWORDS, _now(), _new_id(). Only the DB client files import from there.

  This file — pipeline-layer constants: everything the sleep pipeline
      (memory_selector, entity_extractor, entity_resolver, subgraph_retriever,
      operation_proposer, validator, sleep_scheduler) needs.
      Imports NODE_TYPES and RELATION_TYPES from the DB layer and re-exports
      them so pipeline code has exactly one import point for all constants.

TUNING:
  All numeric thresholds and batch sizes are defined here. To tune the
  pipeline's behaviour — make it more aggressive, more conservative, process
  larger batches, require higher confidence before writing — change values
  here. No logic files need to be touched.

PROMPTS:
  Both LLM prompt templates live here so they can be reviewed, tested, and
  iterated on independently of the pipeline code that calls them.
  The entity extraction prompt (ENTITY_EXTRACTION_PROMPT) and the operation
  proposal prompt (OPERATION_PROPOSAL_PROMPT) are the two places where the
  quality of the Knowledge Graph is determined. Poor prompts = poor graph.
"""

from __future__ import annotations

# Re-export from DB layer so pipeline code has one import point
from Database.knowledge_graph.kg_constants import NODE_TYPES, RELATION_TYPES, _STOPWORDS  # noqa: F401


# ===========================================================================
# Pipeline tuning
# ===========================================================================

# Number of memories processed in a single sleep batch.
# Smaller = safer (fewer LLM calls fail together), slower overall.
# Larger = faster, but one bad LLM response corrupts more.
# 10 is a conservative default — tune up once the pipeline is proven stable.
BATCH_SIZE: int = 10

# Maximum number of sleep batches per /sleep invocation.
# Prevents a single /sleep command from running indefinitely on a large
# backlog. The user can type /sleep again to continue.
MAX_BATCHES_PER_SLEEP: int = 20

# Minimum confidence for an extracted entity to be considered for node
# creation. Below this, the entity is logged but not written.
MIN_ENTITY_CONFIDENCE: float = 0.5

# Minimum confidence for a proposed edge to be written.
# Higher than MIN_ENTITY_CONFIDENCE because edges are harder to validate —
# a node that turns out to be wrong is one row to fix, a wrong edge
# corrupts the graph's topology.
MIN_EDGE_CONFIDENCE: float = 0.6

# Confidence required before two candidate nodes are considered the same
# entity and one is renamed/merged into the other.
# Set deliberately high — auto-merge is the most destructive operation
# the sleep pipeline can perform. Below this, the match is noted in
# kg_graph_logs but no merge happens.
MERGE_CONFIDENCE_THRESHOLD: float = 0.85

# Number of hops to traverse when fetching the local subgraph for the
# operation proposer. 1 = only direct neighbours of the resolved nodes.
# 2 would give richer context but costs more tokens per proposal call.
SUBGRAPH_MAX_HOPS: int = 1

# Maximum number of nodes to include in the subgraph context sent to
# the operation proposer. If traversal finds more than this, the highest-
# importance nodes are kept and the rest are truncated.
SUBGRAPH_MAX_NODES: int = 15

# Maximum edges per node included in the subgraph context.
SUBGRAPH_MAX_EDGES_PER_NODE: int = 5

# Setting max retry counts to be attempted while suffering from timeouts - for entity_extractor And operation_proposal
MAX_RETRIES: int = 3

# LLM call timeouts (seconds)
ENTITY_EXTRACTION_TIMEOUT: float = 300.0
OPERATION_PROPOSAL_TIMEOUT: float = 300.0

# Max tokens for each LLM call
ENTITY_EXTRACTION_MAX_TOKENS: int = 1600
OPERATION_PROPOSAL_MAX_TOKENS: int = 1600

# Temperature for both LLM calls.
# Lower than the main model — this is a classification/extraction task,
# not a creative one. Slight non-zero temperature helps the model avoid
# getting stuck on repeated outputs across batches.
PIPELINE_TEMPERATURE: float = 0.2


# ===========================================================================
# Relation metadata
# ===========================================================================
# For each relation type: description for the LLM prompt, default weight
# used when inserting a new edge, and whether direction matters semantically.
#
# symmetric=True means A→B and B→A are equivalent (related_to, knows).
# These are stored as a single directed edge by convention: lower node
# name alphabetically is always the source. The validator enforces this.
#
# default_weight is the starting traversal weight assigned when an edge
# is first inserted. Updated by the sleep pipeline as confidence grows.

RELATION_META: dict[str, dict] = {
    "uses": {
        "description": "One entity actively uses another as a tool, service, or resource.",
        "example": "Seven uses PostgreSQL",
        "default_weight": 0.7,
        "symmetric": False,
    },
    "built_with": {
        "description": "One entity was constructed using another as a component or language.",
        "example": "Seven built_with Python",
        "default_weight": 0.8,
        "symmetric": False,
    },
    "depends_on": {
        "description": "One entity requires another to function correctly.",
        "example": "FastAPI depends_on Starlette",
        "default_weight": 0.75,
        "symmetric": False,
    },
    "contains": {
        "description": "One entity is a container or parent of another.",
        "example": "Seven's Backend contains PostgreSQL",
        "default_weight": 0.7,
        "symmetric": False,
    },
    "created": {
        "description": "One entity (usually a Person or Organization) created another.",
        "example": "Anthropic created Claude",
        "default_weight": 0.8,
        "symmetric": False,
    },
    "replaced": {
        "description": "One entity superseded or replaced another in a specific context.",
        "example": "PostgreSQL replaced SQLite",
        "default_weight": 0.75,
        "symmetric": False,
    },
    "part_of": {
        "description": "One entity is a component or member of a larger entity.",
        "example": "PostgreSQL part_of Seven's Backend",
        "default_weight": 0.7,
        "symmetric": False,
    },
    "related_to": {
        "description": "Two entities are connected but the exact relationship is unclear or general.",
        "example": "FastAPI related_to Python",
        "default_weight": 0.4,
        "symmetric": True,   # direction does not matter — always stored lower→higher name
    },
    "located_in": {
        "description": "One entity is physically or logically located within another.",
        "example": "Anthropic located_in San Francisco",
        "default_weight": 0.65,
        "symmetric": False,
    },
    "knows": {
        "description": "Two people or entities have a connection or awareness of each other.",
        "example": "Alice knows Bob",
        "default_weight": 0.5,
        "symmetric": True,
    },
    "worked_on": {
        "description": "A person or team contributed work to a project or entity.",
        "example": "Alice worked_on Seven",
        "default_weight": 0.7,
        "symmetric": False,
    },
    "prefers": {
        "description": "The user has a preference for one entity over alternatives.",
        "example": "User prefers Python",
        "default_weight": 0.6,
        "symmetric": False,
    },
    "learned": {
        "description": "A person or entity acquired knowledge or skill in another.",
        "example": "Alice learned FastAPI",
        "default_weight": 0.6,
        "symmetric": False,
    },
    "mentions": {
        "description": "One entity references or discusses another without a stronger relationship.",
        "example": "Session mentions PostgreSQL",
        "default_weight": 0.3,  # weakest relation — low traversal priority
        "symmetric": False,
    },
    "contradicts": {
        "description": "One piece of knowledge conflicts with another.",
        "example": "Memory_A contradicts Memory_B",
        "default_weight": 0.5,
        "symmetric": True,
    },
}

# Convenience: frozenset of symmetric relation types for fast membership check
SYMMETRIC_RELATIONS: frozenset[str] = frozenset(
    r for r, meta in RELATION_META.items() if meta["symmetric"]
)

# Convenience: map relation → default_weight for edge insertion
RELATION_DEFAULT_WEIGHTS: dict[str, float] = {
    r: meta["default_weight"] for r, meta in RELATION_META.items()
}


# ===========================================================================
# Node type guidance for LLM prompts
# ===========================================================================
# Plain-English descriptions included in both prompt templates so the LLM
# picks the most specific type rather than defaulting everything to Concept.

NODE_TYPE_GUIDANCE: dict[str, str] = {
    "Person":       "A specific individual — user, developer, researcher, or historical figure.",
    "Project":      "A software project, product, app, or system being built or used.",
    "Technology":   "A programming language, framework, library, tool, database, API, or protocol.",
    "Organization": "A company, team, open-source community, or institution.",
    "Place":        "A physical or logical location — city, country, server region, data center.",
    "Event":        "A discrete occurrence — conference, release, incident, milestone.",
    "Concept":      "An abstract idea, methodology, pattern, or topic that doesn't fit above.",
}


# ===========================================================================
# Validator rules (referenced by validator.py)
# ===========================================================================
# Centralised here so the validator imports these rather than hardcoding them.

# Operations the validator accepts. Any operation type not in this set is
# rejected immediately without looking at its fields.
VALID_OPERATION_TYPES: frozenset[str] = frozenset({
    "insert_edge",
    "update_edge_confidence",
    "deactivate_edge",
    "add_alias",
})

# Required fields for each operation type.
# The validator checks that all required fields are present and non-empty
# before passing the operation to the DB layer.
OPERATION_REQUIRED_FIELDS: dict[str, list[str]] = {
    "insert_edge":            ["source_id", "target_id", "relation", "confidence"],
    "update_edge_confidence": ["edge_id", "confidence"],
    "deactivate_edge":        ["edge_id"],
    "add_alias":              ["node_id", "alias"],
}

# Confidence bounds — the validator clamps to these rather than rejecting.
# A value of 1.02 from the LLM is almost certainly a rounding artefact,
# not a sign of a fundamentally bad operation.
CONFIDENCE_MIN: float = 0.0
CONFIDENCE_MAX: float = 1.0
