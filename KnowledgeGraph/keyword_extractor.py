"""Shared tokenization for graph indexing and lookup."""
import re
import unicodedata

from Database.knowledge_graph.kg_constants import STOPWORDS


def extract_keywords(name: str, heading: str = "") -> list[str]:
    # Unicode normalization keeps non-English names searchable. Preserve
    # first occurrence order so indexing and ranking are deterministic.
    text = unicodedata.normalize("NFKC", f"{name} {heading}").casefold()
    tokens = re.findall(r"[^\W_]+", text, flags=re.UNICODE)
    return list(dict.fromkeys(word for word in tokens if len(word) > 1 and word not in STOPWORDS))
