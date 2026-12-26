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



def test_incomplete_review_resumes_without_duplicate(monkeypatch):
    from Database.memory import memory_reviews_db_client as reviews
    from MemoryManagement.semantic_memory.memory_write_context import source_time
    import pytest

    rows = {}
    db = Mock()
    db.get.side_effect = rows.get
    db.count.side_effect = lambda: len(rows)
    db.add.side_effect = lambda **r: rows.setdefault(r["id"], r)
    db.search.side_effect = lambda *a, **kw: [dict(r, score=0.01) for r in rows.values()]
    memory = SemanticMemory(db)
    memory.store("The user budget is 2500 dollars.")
    time_token = source_time.set(1)
    token = execution_id.set("late-review")
    try:
        with monkeypatch.context() as ctx:
            ctx.setattr(reviews, "add_review", Mock(side_effect=OSError))
            with pytest.raises(OSError):
                memory.store("The user budget is 1500 dollars.")
        memory.recover()
        assert any(r["memory_id"] == "late-review" for r in reviews.pending_reviews())
        assert len(rows) == 2
        assert [r["text"] for r in memory.retrieve("budget")] == ["The user budget is 2500 dollars."]
    finally:
        source_time.reset(time_token)
        execution_id.reset(token)
