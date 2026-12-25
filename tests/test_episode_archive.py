from unittest.mock import Mock
import pytest


@pytest.mark.parametrize("response", [None, {}, {"summary": "partial", "title": "t", "covered_sources": [1]}])
def test_failed_merge_keeps_every_source(monkeypatch, response):
    from MemoryManagement.episodic_memory import memory_lifecycle as life
    monkeypatch.setattr(life.summarizer, "_call_llm_json", lambda *a, **kw: response)
    insert = Mock()
    monkeypatch.setattr(life.episodic_memory_store, "insert_episode", insert)
    assert not life._merge_batch([{"summary": "first"}, {"summary": "second"}], 1)
    insert.assert_not_called()


def test_archive_hides_sources_and_retains_them(monkeypatch):
    from Database import episode_archive as archive
    from MemoryManagement.episodic_memory import episodic_memory_store as store
    db = Mock()
    db.search.return_value = [{"id": key, "text": key, "metadata": {}} for key in ("old", "new")]
    monkeypatch.setattr(store, "_get_db", lambda: db)
    archive.archive(["old"], "new")
    assert [r["id"] for r in store.search_episodes("question")] == ["new"]
    assert not archive.cleanup_candidates()
    db.delete_many.assert_not_called()
