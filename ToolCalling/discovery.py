"""Turn-local search over trusted metadata. Only catalog vectors outlive a turn."""
from collections import Counter
from functools import lru_cache
import logging
import math
import re

log = logging.getLogger(__name__)


_COMMON = frozenset(
    "a an at for from on in the to it that this is i my me can could should would you "
    "please what which how are of do with and or check get current today".split()
)


def _tokens(text):
    return re.findall(r"[^\W_]+", text.casefold())


def lexical(query, documents):
    """BM25 for names, aliases and descriptions, including rare identifiers."""
    terms = set(_tokens(query)) - _COMMON
    counts = [Counter(_tokens(doc)) for doc in documents]
    average = sum(c.total() for c in counts) / len(counts) or 1
    scores = Counter()
    for term in terms:
        df = sum(term in c for c in counts)
        weight = math.log(1 + (len(counts) - df + .5) / (df + .5))
        for i, c in enumerate(counts):
            if c[term]:
                scores[i] += weight * c[term] * 2.2 / (
                    c[term] + 1.2 * (.25 + .75 * c.total() / average)
                )
    peak = max(scores.values(), default=0)
    return [i for i, score in scores.most_common(20) if score >= .35 * peak]


def _normalize(rows):
    import numpy as np
    matrix = np.asarray(rows, dtype=np.float32)
    return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)


@lru_cache(maxsize=2)
def _catalog(encoder, documents):
    return _normalize(encoder(list(documents)))


def semantic(queries, documents):
    from Database.chroma_db import semantic_memory_db
    if semantic_memory_db is None:
        return []
    encode = semantic_memory_db.embed_texts
    catalog = _catalog(encode, documents)
    similarities = _normalize(encode(list(queries))) @ catalog.T
    return [[i for i in row.argsort()[::-1][:20] if row[i] >= max(.32, row.max() - .18)]
            for row in similarities]


class Discovery:
    """Fuse independent rankings, reusing them during bounded follow-up reads."""

    def __init__(self, query, capabilities):
        self.queries = tuple(dict.fromkeys([query[:1000], *capabilities]))
        self._key = None
        self._scores = {}

    def rank(self, tools):
        documents = tuple(
            " ".join([t.name.replace("_", " "), t.description, *sorted(t.tags)])
            for t in tools
        )
        if not documents:
            return {}
        if documents == self._key:
            return self._scores
        rankings = [lexical(q, documents) for q in self.queries]
        try:
            rankings.extend(semantic(self.queries, documents))
        except Exception as exc:
            log.warning("Tool embeddings unavailable (%s), using lexical search", type(exc).__name__)
        # Reciprocal rank fusion. Keep exact-name and explicit-save boosts dominant.
        scores = Counter()
        for ranking in rankings:
            for rank, i in enumerate(ranking[:10], 1):
                scores[tools[i].name] += 12 / (10 + rank)
        # Suppress weak single-list matches when multiple rankings agree.
        # Keep each capability's best result for compound requests.
        anchors = {tools[r[0]].name for r in rankings if r}
        floor = max(scores.values(), default=0) * .4
        self._key = documents
        self._scores = {name: score for name, score in scores.items()
                        if name in anchors or score >= floor}
        return self._scores
