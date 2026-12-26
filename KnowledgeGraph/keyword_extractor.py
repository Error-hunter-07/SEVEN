"""Shared tokenization for graph indexing and lookup."""
import re

from Database.knowledge_graph.kg_constants import STOPWORDS


def extract_keywords(name: str, heading: str = "") -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", f"{name} {heading}".lower())
    return list({word for word in tokens if len(word) > 1 and word not in STOPWORDS})
