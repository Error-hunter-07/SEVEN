"""
KnowledgeGraph/sleep_scheduler.py

Entry point for the Knowledge Graph sleep pipeline.

TRIGGERED BY:
  /sleep      — process up to MAX_BATCHES_PER_SLEEP session batches
  /sleep N    — process up to N session batches

PIPELINE PER SESSION BUNDLE:
  1. memory_selector.get_next_batch()     → list[SessionBundle]
  2. entity_extractor.extract_entities_from_bundle(bundle) → ExtractionResult | None
  3. entity_resolver.resolve_entities(extraction)          → list[ResolutionResult]
  4. subgraph_retriever.fetch_subgraph(resolved)           → Subgraph
  5. operation_proposer.propose_operations(...)            → list[ProposedOperation] | None
  6. validator.validate_operations(proposed)               → list[ValidationResult]
  7. _execute_valid_ops(results)                           → writes to DB
  8. _link_memories_to_nodes(resolved, bundle)             → kg_memory_nodes
  9. kg_sleep_queue_db_client.mark_processed(session_id)      → stamps queue row

  Steps 3–9 are planned against a snapshot and applied in one live SQLite
  transaction. The model request runs before the write lock is acquired.
  Resolutions are checked again under that lock in case the graph changed.

FAILURE HANDLING:
  extraction returns None  → session skipped (stays pending, retried next /sleep)
  extraction returns []    → LLM found nothing; mark_processed() called anyway
                             (the session was examined, just empty)
  proposal returns None    → session skipped (stays pending)
  proposal returns []      → nothing to write; mark_processed() called
  All validator rejections → logged; valid ops executed, session still marked done
  Duplicate edge rejection → auto-converted to update_edge_confidence
  Required write or acknowledgement failure → roll back the session's changes
                                               and leave it pending

SLEEP REPORT:
  run_sleep_cycle() returns a SleepReport dataclass summarising everything
  that happened. cli.py prints summary_lines() after each /sleep call.
"""

# Fix: Retry Loop fix , the sleep cycle was getting into loop of LLM call timeout fails, so added a fix to stop after exceeding MAX_RETRIES
# 08-09-2026

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

from Database.knowledge_graph.kg_sleep_queue_db_client import mark_processed, count_pending
import Database.knowledge_graph.kg_db_client as kg
from KnowledgeGraph.constants import MAX_BATCHES_PER_SLEEP, RELATION_DEFAULT_WEIGHTS, MAX_RETRIES
from KnowledgeGraph.memory_selector import get_next_batch, get_queue_status, SessionBundle
from KnowledgeGraph.entity_extractor import extract_entities_from_bundle, ExtractionResult
from KnowledgeGraph.entity_resolver import resolve_entities, ResolutionResult
from KnowledgeGraph.subgraph_retriever import fetch_subgraph
from KnowledgeGraph.operation_proposer import propose_operations
from KnowledgeGraph.validator import validate_operations
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# Sleep report
# ---------------------------------------------------------------------------

@dataclass
class SleepReport:
    """
    Summary of one run_sleep_cycle() call.

    Returned to cli.py which prints summary_lines() after each /sleep.
    """
    batches_attempted:  int   = 0
    batches_completed:  int   = 0
    batches_skipped:    int   = 0
    sessions_processed: int   = 0
    nodes_created:      int   = 0
    nodes_matched:      int   = 0
    edges_inserted:     int   = 0
    edges_updated:      int   = 0
    edges_deactivated:  int   = 0
    aliases_added:      int   = 0
    ops_rejected:       int   = 0
    ops_converted:      int   = 0   # duplicate → update_edge_confidence conversions
    memories_linked:    int   = 0
    elapsed_seconds:    float = 0.0

    def summary_lines(self) -> list[str]:
        return [
            f"Batches:   {self.batches_completed}/{self.batches_attempted} completed, {self.batches_skipped} skipped",
            f"Sessions:  {self.sessions_processed} processed",
            f"Nodes:     {self.nodes_created} created, {self.nodes_matched} matched",
            f"Edges:     {self.edges_inserted} inserted, {self.edges_updated} updated, {self.edges_deactivated} deactivated",
            f"Aliases:   {self.aliases_added} added",
            f"Rejected:  {self.ops_rejected} ops ({self.ops_converted} auto-converted duplicates)",
            f"Time:      {self.elapsed_seconds:.1f}s",
        ]


# ---------------------------------------------------------------------------
# Internal: execute valid operations
# ---------------------------------------------------------------------------

def _require_write(result, description):
    if not result:
        raise RuntimeError(f"Graph write failed: {description}")
    return result


def _execute_valid_ops(validation_results, report):
    """
    Apply validated operations inside the caller's SQLite transaction.

    Rejected proposals are expected and counted. A failed write is different:
    raise so the caller rolls back the graph and leaves the session pending.
    """
    for vr in validation_results:
        op = vr.op
        if not vr.is_valid:
            report.ops_rejected += 1
            if vr.duplicate_edge_id and op.op_type == "insert_edge":
                # Preserve existing support when the same edge is proposed again.
                edge = kg.get_edge_by_id(vr.duplicate_edge_id)
                confidence = max(float(edge["confidence"]), op.confidence) if edge else op.confidence
                _require_write(kg.update_edge_confidence(vr.duplicate_edge_id, confidence),
                               "update duplicate edge")
                for memory_id in op.evidence_memory_ids:
                    kg.add_evidence_to_edge(vr.duplicate_edge_id, memory_id)
                report.edges_updated += 1
                report.ops_converted += 1
            else:
                log.info("Rejected %s: %s", op.op_type, vr.rejection_reason)
            continue

        if op.op_type == "insert_edge":
            eid = _require_write(kg.insert_edge(
                source_id=op.source_id, target_id=op.target_id, relation=op.relation,
                confidence=op.confidence, weight=RELATION_DEFAULT_WEIGHTS.get(op.relation, 0.5),
                evidence_memory_ids=op.evidence_memory_ids), "insert edge")
            _require_write(kg.log_graph_operation("insert_edge", "edge", eid,
                details={"relation": op.relation, "confidence": op.confidence},
                source="sleep_pipeline"), "audit edge")
            report.edges_inserted += 1
        elif op.op_type == "update_edge_confidence":
            _require_write(kg.update_edge_confidence(op.edge_id, op.confidence), "update edge")
            report.edges_updated += 1
        elif op.op_type == "deactivate_edge":
            _require_write(kg.deactivate_edge(op.edge_id), "deactivate edge")
            _require_write(kg.log_graph_operation("deactivate_edge", "edge", op.edge_id,
                details={"reasoning": op.reasoning}, source="sleep_pipeline"), "audit deactivation")
            report.edges_deactivated += 1
        elif op.op_type == "add_alias":
            if kg.add_alias(op.node_id, op.alias):
                report.aliases_added += 1
            elif op.alias.strip().lower() not in kg.get_aliases_for_node(op.node_id):
                raise RuntimeError("Graph write failed: add alias")
        else:
            raise RuntimeError(f"Unexpected validated operation: {op.op_type}")


# ---------------------------------------------------------------------------
# Internal: link memories to resolved nodes
# ---------------------------------------------------------------------------

def _link_memories_to_nodes(resolved, bundle, report):
    for res in resolved:
        if not res.node_id:
            continue
        # Only link facts that mention this entity. Session membership alone
        # does not establish evidence for every entity in the global graph.
        names = [res.entity.name, *res.entity.aliases]
        import re
        patterns = [re.compile(r"(?<!\w)" + re.escape(n) + r"(?!\w)", re.I)
                    for n in names if n]
        pairs = list(zip(bundle.semantic_memory_ids, getattr(bundle, "semantic_texts", [])))
        if bundle.episodic_memory_id:
            pairs.append((bundle.episodic_memory_id, getattr(bundle, "episode_text", "")))
        for mem_id, text in pairs:
            if not any(pattern.search(text) for pattern in patterns):
                continue
            # Existing links are safe on replay. A missing link after a
            # failed insert must abort the transaction.
            if kg.memory_link_exists(res.node_id, mem_id):
                continue
            _require_write(kg.link_memory_to_node(
                node_id=res.node_id, memory_id=mem_id,
                memory_type="episodic" if mem_id == bundle.episodic_memory_id else "semantic",
                relevance=res.entity.confidence), "link memory")
            report.memories_linked += 1


# ---------------------------------------------------------------------------
# Internal: process one SessionBundle through the full pipeline
# ---------------------------------------------------------------------------

def _process_bundle(bundle, report):
    from Database import local_db
    from Database.knowledge_graph.kg_sleep_queue_db_client import get_session_entry

    extraction = extract_entities_from_bundle(bundle)
    if extraction is None:
        return False

    # Resolve against an isolated SQLite snapshot first. The proposer needs
    # node IDs, including IDs for new nodes, before it can generate edges.
    # This keeps the LLM request outside the live database write transaction.
    with local_db.snapshot_connection():
        preview = resolve_entities(extraction, strict=True)
        planned_ids = {r.entity.name: r.node_id for r in preview if r.is_new}
        subgraph = fetch_subgraph(preview) if any(r.node_id for r in preview) else None
        proposed = (propose_operations(preview, subgraph, [bundle], extraction.candidate_relations)
                    if subgraph is not None else [])

    if proposed is None:
        return False

    changes = SleepReport()
    # Re-resolve under the write lock. Another writer may have changed the
    # graph while the model was planning. Reject a stale plan and retry it.
    # All client commits are deferred until the queue stamp also succeeds.
    with local_db.atomic_transaction():
        entry = get_session_entry(bundle.session_id)
        if entry is None:
            raise RuntimeError("Sleep queue entry is missing")
        if entry.get("processed_at"):
            return True
        resolved = resolve_entities(extraction, planned_node_ids=planned_ids, strict=True)
        if [r.node_id for r in resolved] != [r.node_id for r in preview]:
            raise RuntimeError("Graph changed during planning; retry session")

        for r in resolved:
            if not r.node_id:
                continue
            if r.is_new:
                changes.nodes_created += 1
                _require_write(kg.log_graph_operation("insert_node", "node", r.node_id,
                    details={"name": r.node_name, "type": r.entity.type, "session_id": bundle.session_id},
                    source="sleep_pipeline"), "audit node")
            else:
                changes.nodes_matched += 1

        # Validate each operation against the transaction's current state.
        # Earlier operations may have created an edge or changed its status.
        allowed_nodes = set(subgraph.nodes if subgraph else ()) | {r.node_id for r in preview if r.node_id}
        allowed_edges = {e["id"] for e in subgraph.edges} if subgraph else set()
        allowed_memories = set(bundle.semantic_memory_ids) | {bundle.episodic_memory_id}
        for operation in proposed:
            # A valid database ID alone does not authorize a model proposal.
            if (operation.source_id and operation.source_id not in allowed_nodes
                or operation.target_id and operation.target_id not in allowed_nodes
                or operation.node_id and operation.node_id not in allowed_nodes
                or operation.edge_id and operation.edge_id not in allowed_edges
                or any(mid not in allowed_memories for mid in operation.evidence_memory_ids)):
                raise ValueError("Unknown graph evidence or target")
            checked = validate_operations([operation], strict=True)
            if any(not item.is_valid and not item.duplicate_edge_id for item in checked):
                raise ValueError("Invalid proposed graph change")
            _execute_valid_ops(checked, changes)
        _link_memories_to_nodes(resolved, bundle, changes)
        _require_write(mark_processed(bundle.session_id), "acknowledge sleep session")

    # Report only committed changes. Failed attempts may have executed
    # several statements before rollback, so their counters are discarded.
    for name in ("nodes_created", "nodes_matched", "edges_inserted", "edges_updated",
                 "edges_deactivated", "aliases_added", "ops_rejected", "ops_converted",
                 "memories_linked"):
        setattr(report, name, getattr(report, name) + getattr(changes, name))
    return True


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_sleep_cycle(
    max_batches:    int  = MAX_BATCHES_PER_SLEEP,
    batch_size:     int  = 1,
    print_progress: bool = True,
) -> SleepReport:
    """
    Run the Knowledge Graph sleep pipeline for up to `max_batches` batches.

    Each batch processes ONE session (batch_size=1 by default). Processing
    sessions one at a time gives the entity resolver the best chance of
    building on prior work: session 1 creates nodes, session 2 matches them.

    Args:
      max_batches:    Max sessions to process in one /sleep call.
                      Defaults to MAX_BATCHES_PER_SLEEP from constants.py.
      batch_size:     Sessions per memory_selector call. Keep at 1.
      print_progress: Print progress to stdout (for CLI use).

    Returns:
      SleepReport summarising what happened.
    """
    report    = SleepReport()
    t_start   = time.time()
    pending   = count_pending()

    if pending == 0:
        if print_progress:
            print("[Sleep] Nothing to process — knowledge graph is up to date.")
        report.elapsed_seconds = time.time() - t_start
        return report

    if print_progress:
        print(f"[Sleep] {pending} session(s) pending. Processing up to {max_batches}...")

    # Failed sessions are skipped for this cycle while remaining durable.
    attempted = set()
    for batch_num in range(max_batches):
        bundles = [b for b in get_next_batch(batch_size=max_batches + len(attempted))
                   if b.session_id not in attempted]
        if not bundles:
            log.info("run_sleep_cycle: no more pending sessions after %d batches.", batch_num)
            break

        bundle = bundles[0]   # batch_size=1
        session_id = bundle.session_id
        attempted.add(session_id)

        # Fix to prevent retry loops due to LLM response timeout

        session_success = False

        # Inner Loop for every session for retrying, if exceeded MAX_RETRIES then break out and end Sleep cycle
        for attempt in range(MAX_RETRIES + 1):
            if attempt > 0:
                log.warning(
                    "Retrying session %s (Attempt %d/%d)...", session_id, attempt, MAX_RETRIES
                )
                if print_progress:
                    print(f"[Sleep] Retrying session {session_id[:12]}... (Attempt {attempt}/{MAX_RETRIES})", flush=True)

            report.batches_attempted += 1
            if print_progress and attempt == 0:
                remaining = count_pending()
                print(
                    f"[Sleep] Processing session {batch_num + 1}/{max_batches} "
                    f"({remaining} remaining): {session_id[:12]}...",
                    flush=True,
                )

            try:
                should_mark = _process_bundle(bundle, report)
            except Exception:
                log.exception(
                    "run_sleep_cycle: unhandled error processing session=%s — skipping.",
                    session_id,
                )
                should_mark = False

            if should_mark:
                # The queue stamp was committed with the graph changes.
                report.batches_completed += 1
                session_success = True
                report.sessions_processed += 1
                break # Breaking the inner loop on success
            else:
                report.batches_skipped += 1
    
        if not session_success:
            log.warning(
                "Exceeded maximum retries (%d) for session %s. Skipping for this cycle.",
                MAX_RETRIES, session_id
            )
            if print_progress:
                print(f"[Sleep] Session {session_id[:12]} failed after all retries. Skipping to next batch.", flush=True)
            
            # Leave the failed row pending and continue with other sessions.
            continue

    report.elapsed_seconds = time.time() - t_start

    if print_progress:
        print("[Sleep] Complete.")
        for line in report.summary_lines():
            print(f"  {line}")

    return report
