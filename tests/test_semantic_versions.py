from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("first,second", [
    ("User's budget for the August holiday is 20000 rupees.",
     "User's budget for the August holiday is 30000 rupees."),
    ("User prefers to work remotely on Fridays.", "User does not prefer to work remotely on Fridays."),
])
def test_current_and_historical_recall(first, second, monkeypatch):
    from MemoryManagement.semantic_memory import semantic_memory as module
    monkeypatch.setattr(module.session_memory_tracker, "record", lambda _: None)
    backend = Mock()
    backend.count.return_value = 0
    rows = {}
    backend.add.side_effect = lambda **row: rows.setdefault(row["id"], row)
    backend.get.side_effect = rows.get
    backend.update.side_effect = lambda id, metadata: rows[id]["metadata"].update(metadata) or True
    backend.find_duplicate.side_effect = lambda *a, **kw: next(iter(rows.values()), None)
    backend.search.side_effect = lambda **kw: list(rows.values())
    memory = module.SemanticMemory.__new__(module.SemanticMemory)
    memory._db = backend
    old = memory.store(first)
    current = memory.store(second)
    assert old != current
    assert [r["id"] for r in memory.retrieve(second)] == [current]
    assert [r["id"] for r in memory.versions(current)] == [current, old]


def test_comparison_respects_subject_and_scope():
    from MemoryManagement.semantic_memory.fact_comparison import Claim, Decision, compare
    a = Claim("User likes Python", {})
    assert compare(a, Claim("User enjoys Python", {})) == Decision.SAME
    assert compare(Claim("Laptop budget is 20000", {}), Claim("Phone budget is 30000", {})) == Decision.SEPARATE
    first = Claim("Project uses Python", {"subject": "seven", "attribute": "language", "value": "Python"})
    next_fact = Claim("Project uses Java", {**first.meta, "value": "Java"})
    assert compare(first, next_fact) == Decision.REVIEW
    assert compare(first, Claim(next_fact.text, {**next_fact.meta, "correction": True})) == Decision.CORRECTION
