from unittest.mock import Mock
from MemoryManagement.semantic_memory.semantic_memory_store import SemanticMemory
from MemoryManagement.semantic_memory.memory_write_context import execution_id


def test_delayed_replay_preserves_correction():
    rows = {}
    db = Mock()
    db.get.side_effect = rows.get
    db.count.side_effect = lambda: len(rows)
    db.add.side_effect = lambda **r: rows.setdefault(r["id"], r)
    db.update.side_effect = lambda id, metadata: rows[id]["metadata"].update(metadata) or True
    db.search.side_effect = lambda *a, **kw: [dict(r, score=0.01) for r in rows.values()]
    memory = SemanticMemory(db)
    for amount in (1500, 2500, 1500):
        token = execution_id.set(str(amount))
        try:
            assert memory.store(f"The user budget is {amount} dollars.") == str(amount)
        finally:
            execution_id.reset(token)
    assert [r["id"] for r in memory.retrieve("budget")] == ["2500"]
    db.list_metadata.return_value = [(k, r["metadata"]) for k, r in rows.items()]
    assert not memory.integrity_issues()
