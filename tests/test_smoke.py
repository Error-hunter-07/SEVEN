"""Offline smoke checks for the current SQLite, scratchpad and tool interfaces."""
import uuid


def test_sqlite_working_memory_roundtrip(isolated_data):
    from Database import local_db
    from Database.memory import working_memory_db_client as memory
    from pathlib import Path

    assert Path(local_db.DB_PATH).parent == Path(isolated_data)
    session = str(uuid.uuid4())
    memory_id = memory.insert_working_memory(session, "note", "test_key", {"text": "value"})
    assert memory_id
    rows = memory.get_all_current_session_working_memory(session)
    assert any(row[0] == memory_id and row[2] == "test_key" and row[3] == {"text": "value"} for row in rows)
    assert memory.delete_working_memory(memory_id)


def test_session_snapshot_and_chunk_roundtrip():
    from Database.sessions import active_sessions_db_client as sessions

    session = str(uuid.uuid4())
    sessions.start_session(session)
    try:
        sessions.record_completed_turn(session)
        assert sessions.save_full_conversation(session, [{"role": "user", "content": "hello"}])
        assert sessions.get_full_conversation(session)[0]["content"] == "hello"
        sessions.append_chunk_summary(session, "A test conversation.")
        assert sessions.get_chunk_summaries(session) == ["A test conversation."]
        assert sessions.get_turn_count(session) == 1
    finally:
        sessions.close_session(session)


def test_scratchpad_task_lifecycle():
    from MemoryManagement.shortterm_memory.scratchpad import scratchpad, clear_scratchpad

    clear_scratchpad()
    try:
        scratchpad.set_current_goal("Test goal")
        scratchpad.add_subtask("First step")
        scratchpad.mark_subtask_completed("First step")
        assert scratchpad.get_current_goal() == "Test goal"
        assert "First step" in scratchpad.get_completed_subtasks()
    finally:
        clear_scratchpad()


def test_tool_registry_is_well_formed():
    from ToolCalling.register import registry

    tools = registry.list_tools()
    assert tools
    assert len({tool.name for tool in tools}) == len(tools)
    assert all(tool.name and tool.description and callable(tool.func) for tool in tools)
    assert not {"insert_working_memory", "update_working_memory"}.intersection(t.name for t in tools)


def test_semantic_memory_dedup_and_polarity_with_fake_backend(monkeypatch):
    from unittest.mock import Mock
    from MemoryManagement.semantic_memory import semantic_memory as module

    backend = Mock()
    backend.count.return_value = 0
    backend.find_duplicate.return_value = None
    backend.add.return_value = True
    memory = module.SemanticMemory.__new__(module.SemanticMemory)
    memory._db = backend
    monkeypatch.setattr(module.session_memory_tracker, "record", lambda _: None)
    first = memory.store("User enjoys hiking", category="preferences", polarity="positive")
    assert first and backend.add.call_count == 1
    backend.find_duplicate.return_value = {
        "id": first, "text": "User enjoys hiking",
        "metadata": {"category": "preferences", "polarity": "positive", "access_count": 0},
    }
    # Exercise the paraphrase path without claiming to test embedding similarity.
    backend.find_duplicate.side_effect = [None, backend.find_duplicate.return_value]
    second = memory.store("User avoids hiking", category="preferences", polarity="negative")
    assert second and second != first
    backend.find_duplicate.side_effect = [backend.find_duplicate.return_value]
    assert memory.store("User enjoys hiking", category="preferences", polarity="positive") == first
    backend.update.assert_called()
