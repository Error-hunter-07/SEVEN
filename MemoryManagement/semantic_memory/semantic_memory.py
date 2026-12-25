"""
High-level semantic memory API.
Everything above this layer (tools, retriever, extractor) uses this class.
Everything below this layer (ChromaDB) is hidden inside Database/chroma_db.py.

This class never imports chromadb directly — only VectorDBClient.
"""

from __future__ import annotations
import threading

from Database.chroma_db import semantic_memory_db
from VectorDBClient.VectorClient import VectorDBClient

from MemoryManagement.semantic_memory import memory_lifecycle, promotion
import SessionManager.session_memory_tracker as session_memory_tracker
from GlobalHelpers.logger import get_logger

from .fact_comparison import Claim, Decision, candidates, compare
from .write_identity import execution_id

log = get_logger(__name__)
_write_lock = threading.RLock()


class SemanticMemory:

    def __init__(self, db: VectorDBClient | None = None):
        # Allow injecting a different backend (useful for tests)
        self._db = db or semantic_memory_db
        self._injected = db is not None
        # Don't start lifecycle immediately — ChromaDB may still be loading
        threading.Thread(target=self._start_lifecycle_when_ready, daemon=True).start()

    def _start_lifecycle_when_ready(self):
        import Database.chroma_db as chroma_module
        ready = chroma_module.wait_for_chroma(timeout=120)
        if not ready or chroma_module.semantic_memory_db is None:
            log.warning("ChromaDB never became ready — lifecycle skipped.")
            return
        if not self._injected:
            self._db = chroma_module.semantic_memory_db
        memory_lifecycle.start(chroma_module.semantic_memory_db)
    # ---------------------------------------------------------------- write

    def store(
        self,
        text: str,
        importance: float = 0.5,
        category: str     = "other",
        polarity: str     = "neutral",
        source: str       = "conversation",
        fact: dict | None = None,
    ) -> str | None:
        """Serialize competing foreground and background corrections."""
        with _write_lock:
            return self._store(text, importance, category, polarity, source, fact or {})

    def _store(self, text, importance, category, polarity, source, fact):
        if self._db is None:
            log.warning("store: DB not available.")
            return None

        text = text.strip()
        if not promotion.eligible(text, source):
            return None

        if self._db.count() > memory_lifecycle.MAX_MEMORIES:
            memory_lifecycle._prune(self._db)

        fields = {k: str(fact[k]) if fact.get(k) is not None else "" for k in
                  ("subject", "attribute", "unit", "period", "scope", "value")}
        fields.update(category=category, polarity=polarity, correction=fact.get("correction") is True)
        incoming = Claim(text, fields)
        corrections = []
        review = False
        for row in candidates(self._db, text):
            meta = row["metadata"]
            if meta.get("pending_review") and row["text"] == text:
                return row["id"]
            if meta.get("superseded_by") or meta.get("pending_review"):
                continue
            decision = compare(Claim(row["text"], meta), incoming)
            if decision == Decision.SAME:
                saved = self._db.update(id=row["id"], metadata={
                    "access_count": int(meta.get("access_count", 0)) + 1,
                    "last_accessed": VectorDBClient.now_iso(),
                    "importance": max(float(meta.get("importance", 0.5)), importance),
                })
                return row["id"] if saved else None
            if decision == Decision.CORRECTION:
                corrections.append(row["id"])
            if decision == Decision.REVIEW:
                review = True

        review = review or len(corrections) > 1
        previous = corrections[0] if corrections and not review else ""
        mem_id = execution_id.get() or VectorDBClient.new_id()
        now    = VectorDBClient.now_iso()
        success = self._db.add(
            id=mem_id,
            text=text,
            metadata={
                "importance":    importance,
                **fields,
                "supersedes": previous,
                "pending_review": review,
                "source":        source,
                "created_at":    now,
                "decay_cycles_applied": 0,
                "last_accessed": now,
                "access_count":  0,
            },
        )
        if not success:
            return None
        if previous and not self._db.update(id=previous, metadata={"superseded_by": mem_id}):
            # Do not acknowledge an incomplete correction.
            self._db.delete(mem_id)
            return None
        if not review:
            session_memory_tracker.record(mem_id)
        return mem_id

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
        if not hasattr(self._db, "get_many"):
            # Backend doesn't support batch fetch (e.g. a test double) —
            # fall back to one get() per id.
            results = []
            for mem_id in ids:
                r = self._db.get(mem_id)
                if r is not None:
                    results.append(r)
            return results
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
        memories = self.retrieve(query=query, k=k, min_importance=min_importance, category=category, update_access=False)   # never write during prompt building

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