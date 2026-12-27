"""
High-level semantic memory API.
Everything above this layer (tools, retriever, extractor) uses this class.
Everything below this layer (ChromaDB) is hidden inside Database/chroma_db.py.

This class never imports chromadb directly — only VectorDBClient.
"""

from __future__ import annotations
import threading

from VectorDBClient.vector_db_client import VectorDBClient

from MemoryManagement.semantic_memory import semantic_memory_lifecycle as memory_lifecycle
from MemoryManagement.semantic_memory import memory_promotion_policy as promotion
import SessionManager.session_memory_tracker as session_memory_tracker
from GlobalHelpers.logger import get_logger

from Database.memory import memory_reviews_db_client
from .fact_matcher import Claim, Decision, candidates, compare_facts
from Database.memory import semantic_write_operations_db_client as journal
from .memory_write_context import execution_id, source_time
import time

log = get_logger(__name__)
_write_lock = threading.RLock()


class SemanticMemory:

    def __init__(self, db: VectorDBClient | None = None):
        self._db = db

    def attach_backend(self, db: VectorDBClient) -> None:
        """Bind the application backend after embedding initialization."""
        self._db = db

    def store(
        self,
        text: str,
        importance: float = 0.5,
        category: str     = "other",
        polarity: str     = "neutral",
        source: str       = "conversation",
        fact: dict | None = None,
        session_id: str | None = None,
    ) -> str | None:
        """Serialize competing foreground and background corrections."""
        with _write_lock:
            return self._store(text, importance, category, polarity, source, fact or {}, session_id)

    def _store(self, text, importance, category, polarity, source, fact, session_id=None):
        if self._db is None:
            log.warning("store: DB not available.")
            return None

        text = text.strip()
        if not promotion.is_eligible_for_promotion(text, source):
            return None

        key = execution_id.get()
        if key:
            prior = journal.get(key)
            if prior:
                return self._apply(prior)
            # Legacy stable IDs may already be historical. Never reactivate them.
            existing = self._db.get(key)
            if existing:
                return key if existing["text"] == text else None

        if self._db.count() > memory_lifecycle.MAX_MEMORIES:
            memory_lifecycle.prune(self._db)

        fields = {k: str(fact[k]) if fact.get(k) is not None else "" for k in
                  ("subject", "attribute", "unit", "period", "scope", "value")}
        fields.update(category=category, polarity=polarity, correction=fact.get("correction") is True)
        fields["source_time"] = source_time.get() or time.time()
        incoming = Claim(text, fields)
        corrections = []
        review = False
        review_candidates = []
        for row in candidates(self._db, text):
            meta = row["metadata"]
            if meta.get("pending_review") and row["text"] == text:
                return row["id"]
            if meta.get("superseded_by") or meta.get("pending_review"):
                continue
            decision = compare_facts(Claim(row["text"], meta), incoming)
            if decision == Decision.SAME:
                patch = {
                    "access_count": int(meta.get("access_count", 0)) + 1,
                    "last_accessed": VectorDBClient.now_iso(),
                    "importance": max(float(meta.get("importance", 0.5)), importance),
                }
                if key:
                    return self._apply(journal.prepare(key, row["id"], {"patch": patch}))
                return row["id"] if self._db.update(id=row["id"], metadata=patch) else None
            if decision == Decision.CORRECTION:
                if meta.get("source_time", 0) > fields["source_time"]:
                    decision = Decision.REVIEW
                else:
                    corrections.append(row["id"])
            if decision == Decision.REVIEW:
                review = True
                review_candidates.append(row["id"])

        review = review or len(corrections) > 1
        previous = corrections[0] if corrections and not review else ""
        mem_id = execution_id.get() or VectorDBClient.new_id()
        now    = VectorDBClient.now_iso()
        metadata = {
                "importance":    importance,
                **fields,
                "supersedes": previous,
                "pending_review": review,
                "source":        source,
                "created_at":    now,
                "decay_cycles_applied": 0,
                "last_accessed": now,
                "access_count":  0,
            }
        from GlobalHelpers.logger import get_session_id
        plan = dict(text=text, metadata=metadata, candidates=review_candidates + corrections,
                    session=session_id or get_session_id())
        return self._apply(journal.prepare(key or mem_id, mem_id, plan))

    def _apply(self, operation):
        target = operation["memory_id"]
        plan = operation["plan"]
        if operation["status"] == "done":
            return target
        if "patch" in plan:
            if not self._db.update(id=target, metadata=plan["patch"]):
                return None
        else:
            meta = plan["metadata"]
            row = self._db.get(target)
            if not row:
                if not self._db.add(id=target, text=plan["text"], metadata=meta):
                    return None
                row = self._db.get(target)
            if not row or row["text"] != plan["text"]:
                return None
            previous = meta["supersedes"]
            if previous:
                old = self._db.get(previous)
                if (not old or target == previous or row["metadata"].get("superseded_by")
                        or old["metadata"].get("superseded_by") not in (None, "", target)):
                    return None
                if not self._db.update(id=previous, metadata={"superseded_by": target}):
                    return None
            if meta["pending_review"]:
                memory_reviews_db_client.add_review(target, plan["candidates"])
            elif plan["session"] != "no-session":
                session_memory_tracker.record(target, plan["session"])
            else:
                session_memory_tracker.record(target)
        journal.complete(operation["operation_id"])
        return target

    def recover(self):
        with _write_lock:
            for operation in journal.pending():
                try:
                    if not self._apply(operation):
                        log.warning("Unresolved semantic operation %s", operation["operation_id"])
                except Exception:
                    log.exception("Semantic reconciliation failed")

    def integrity_issues(self):
        records = dict(self._db.list_metadata())
        issues = set()
        for origin in records:
            seen = set()
            current = origin
            while current:
                if current in seen or current not in records:
                    issues.add((origin, "cycle" if current in seen else "missing target"))
                    break
                seen.add(current)
                current = records[current].get("superseded_by")
        return sorted(issues)

    def pending_reviews(self):
        """Expose unresolved candidates without presenting them as current facts."""
        return self._db.get_by_metadata(where={"pending_review": True}) if self._db else []

    def versions(self, memory_id):
        """Follow a fact's history from its current version back to its origin."""
        rows, visited = [], set()
        while self._db and memory_id and memory_id not in visited:
            visited.add(memory_id)
            row = self._db.get(memory_id)
            if not row:
                break
            rows.append(row)
            memory_id = row["metadata"].get("supersedes")
        return rows

    def is_available(self) -> bool:
        return self._db is not None

    def delete(self, memory_id: str) -> bool:
        if self._db is None:
            return False
        return self._db.delete(memory_id)

    # ---------------------------------------------------------------- read

    def retrieve(
        self,
        query: str,
        k: int             = 5,
        min_importance: float | None = None,
        category: str | None         = None,
        update_access: bool = False,   # FIX 1: default False — don't write on reads
    ) -> list[dict]:
        """
        Return the k most relevant memories for `query`.

        Args:
            query:          The current user message or topic to search against.
            k:              Max number of memories to return.
            min_importance: Optional floor — only return memories with
                            importance >= this value.
            category:       Optional filter — only return memories in this category.

        Returns:
            List of dicts: [{id, text, metadata, score}, ...]
            Sorted by relevance (lowest cosine distance first).
        """
        if self._db is None:
            return []

        where = self._build_where(min_importance, category)
        limit = max(k, 1)
        while True:
            hits = self._db.search(query=query, k=limit, where=where)
            results = [row for row in hits if not row["metadata"].get("superseded_by")
                       and not row["metadata"].get("pending_review")][:k]
            if len(results) >= k or len(hits) < limit:
                break
            limit *= 2

        # FIX 1: Only update access metadata when explicitly requested.
        # Previously this fired on EVERY turn (5 writes per prompt build)
        # which was blocking the main thread and causing empty responses.
        # Now only called when the LLM explicitly searches via tool call.
        if update_access:
            for r in results:
                meta = r["metadata"]
                self._db.update(
                    id=r["id"],
                    metadata={
                        **meta,
                        "last_accessed": VectorDBClient.now_iso(),
                        "access_count": int(meta.get("access_count", 0)) + 1,
                    },
                )
 
        return results

    def get_by_ids(self, ids: list[str]) -> list[dict]:
        """
        Fetch specific memories by id, no search involved. Used to
        resolve an episode's related_semantic_memory_ids into actual
        fact text/metadata — e.g. the episodic search tool compiling
        "here's the episode, and here are the facts tied to it" in one
        response.

        Silently drops any id that no longer exists (a linked semantic
        memory can outlive its own dedup/prune cycle independent of the
        episode that referenced it) rather than erroring on a partial
        miss.
        """
        if self._db is None or not ids:
            return []
        return self._db.get_many(ids)

    def retrieve_as_text(
        self,
        query: str,
        k: int                       = 5,
        min_importance: float | None = None,
        category: str | None         = None,
    ) -> str:
        """
        Same as retrieve() but returns a formatted string ready to inject
        into the system prompt (used by memory_retriever.py).
        """
        try:
            memories = self.retrieve(query=query, k=k, min_importance=min_importance, category=category, update_access=False)
        except RuntimeError:
            log.exception("Optional evidence unavailable")
            return ""   # never write during prompt building

        RELEVANCE_THRESHOLD = 0.5
        
        memories = [m for m in memories if m["score"] <= RELEVANCE_THRESHOLD]
        if not memories:
            return ""

        lines = ["LONG-TERM MEMORY (semantic):"]
        for i, m in enumerate(memories, 1):
            meta     = m["metadata"]
            mem_category = meta.get("category", "")      # FIX 3: renamed to avoid shadowing parameter
            imp      = meta.get("importance", "")
            lines.append(f"  {i}. [{mem_category}] {m['text']}  (importance: {imp})")
        return "\n".join(lines)

    def count(self) -> int:
        if self._db is None:
            return 0
        return self._db.count()

    # ---------------------------------------------------------------- internal

    @staticmethod
    def _build_where(
        min_importance: float | None,
        category: str | None,
    ) -> dict | None:
        """Build a ChromaDB `where` filter from optional constraints."""
        filters = []
        if min_importance is not None:
            filters.append({"importance": {"$gte": min_importance}})
        if category:
            filters.append({"category": {"$eq": category}})

        if len(filters) == 0:
            return None
        if len(filters) == 1:
            return filters[0]
        return {"$and": filters}


# FIX 2: Module-level singleton — all three files (memory_retriever,
# semantic_memory_tool, memory_extractor) import THIS instead of calling
# SemanticMemory() themselves. One instance, one ChromaDB connection.
semantic_memory = SemanticMemory()