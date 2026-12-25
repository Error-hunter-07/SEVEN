from unittest.mock import Mock


def test_temporary_turn_and_session_only_fact_do_not_promote(monkeypatch):
    from MemoryManagement.semantic_memory import memory_extractor as extractor
    from MemoryManagement.semantic_memory.promotion import eligible, explicit_request
    extract = Mock(return_value=[{"memory": "Use lists", "scope": "session"}])
    store = Mock()
    monkeypatch.setattr(extractor, "_extract_facts_from_snippet", extract)
    monkeypatch.setattr(extractor.semantic_memory, "store", store)
    extractor.extract_and_store_batch([("For this answer use lists", "OK")])
    extract.assert_not_called()
    extractor.extract_and_store_batch([("Explain tuples?", "OK")], strict=True)
    store.assert_not_called()
    assert not eligible("User completed a task", "session_end")
    assert not eligible("Use lists", "reflection_consolidation", "session")
    assert not explicit_request("Remember this for this session only")
    assert explicit_request("Remember I prefer Python")
