from unittest.mock import Mock
import pytest


@pytest.mark.parametrize("response", [None, {}, {"summary": "partial", "title": "t", "covered_sources": [1]}])
def test_failed_merge_keeps_every_source(monkeypatch, response):
    from MemoryManagement.episodic_memory import episodic_memory_lifecycle as life
    monkeypatch.setattr(life.summarizer, "_call_llm_json", lambda *a, **kw: response)
    insert = Mock()
    monkeypatch.setattr(life.episodic_memory_store, "insert_episode", insert)
    assert not life._merge_batch([{"summary": "first"}, {"summary": "second"}], 1)
    insert.assert_not_called()


def test_archive_hides_sources_and_retains_them(monkeypatch):
    from MemoryManagement.episodic_memory import episode_archiver as archive
    from MemoryManagement.episodic_memory import episodic_memory_store as store
    db = Mock()
    db.search.return_value = [{"id": key, "text": key, "metadata": {}} for key in ("old", "new")]
    monkeypatch.setattr(store, "_get_db", lambda: db)
    archive.archive(["old"], "new")
    assert [r["id"] for r in store.search_episodes("question")] == ["new"]
    assert not archive.cleanup_candidates()
    db.delete_many.assert_not_called()


def test_verified_merge_keeps_queued_graph_evidence(monkeypatch):
    from KnowledgeGraph import memory_selector
    from MemoryManagement.episodic_memory import episodic_memory_lifecycle as life
    from MemoryManagement.episodic_memory import episode_archiver

    store = life.episodic_memory_store
    db = Mock()
    records = {key: {"id": key, "text": key, "metadata": {}} for key in ("src1", "src2")}
    db.get.side_effect = records.get
    db.add.side_effect = lambda **row: records.setdefault(row["id"], row)
    db.get_by_metadata.side_effect = lambda **kw: list(records.values())
    monkeypatch.setattr(store, "_get_db", lambda: db)
    monkeypatch.setattr(life.summarizer, "_call_llm_json", lambda *args, **kw: {
        "title": "Combined", "summary": "Both sessions", "covered_sources": [1, 2]})
    batch = [store.get_episode_by_id(key) for key in records]
    assert life._merge_batch(batch, 1)
    assert {"src1", "src2"} <= episode_archiver.records.archived_ids()
    assert [ep["summary"] for ep in store.get_recent_episodes()] == ["Both sessions"]
    assert memory_selector._fetch_episode_text("src2") == "src2"
    db.delete_many.assert_not_called()
