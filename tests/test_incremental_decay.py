from datetime import datetime, timedelta, timezone
from unittest.mock import Mock


def test_restarts_preserve_reinforcement_and_legacy_importance():
    from MemoryManagement.semantic_memory.memory_lifecycle import _apply_decay

    created = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat()
    rows = {"new": {"importance": 1, "created_at": created, "decay_cycles_applied": 0},
            "old": {"importance": 0.7, "created_at": created}}
    db = Mock()
    db._collection.get.return_value = {"ids": list(rows), "metadatas": list(rows.values())}
    db._collection.update.side_effect = lambda ids, metadatas: rows[ids[0]].update(metadatas[0])
    for _ in range(10):
        _apply_decay(db)
    assert rows["new"]["importance"] == 0.9604
    assert rows["old"]["importance"] == 0.7
    rows["new"].update(importance=1, created_at=(datetime.now(timezone.utc) - timedelta(days=90)).isoformat())
    _apply_decay(db)
    assert rows["new"]["importance"] == 0.98
