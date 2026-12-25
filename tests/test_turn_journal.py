import json
from unittest.mock import Mock


def test_timeout_and_resume_never_repeat_insert(monkeypatch):
    from Database import turn_journal as journal, local_db
    from LLMEngine import turn_recovery
    from ToolCalling import executor
    from Tools import working_memory_tool

    monkeypatch.setattr(working_memory_tool, "_get_session_id", lambda: "write-test")
    call = {"id": "native", "function": {"name": "add_scratchpad_memory_update",
            "arguments": {"memory_type": "working_memory", "key": "note", "value": "hello"}}}

    def interrupted(query, progress, execute, turn_id):
        result = execute(native_tool_calls=[call])
        assert json.loads(result["native"])["record_id"]
        assert execute(native_tool_calls=[call]) == result
        raise TimeoutError

    answer = turn_recovery.run("write-test", "save note", None, interrupted, executor.execute_tool_calls)
    assert "/resume" in answer and "succeeded" in answer
    turn = journal.interrupted()
    complete = Mock(return_value={"text": "Saved"})
    assert "succeeded" in turn_recovery.resume_turn(turn["id"], complete, Mock())
    assert not complete.call_args.kwargs["use_tools"]
    assert journal.interrupted(turn["id"]) is None
    assert local_db.get_connection().execute(
        "SELECT count(*) FROM working_memory WHERE session_id='write-test'").fetchone()[0] == 1


def test_uncertain_external_write_is_not_reissued(monkeypatch):
    from Database import turn_journal as journal, chroma_db
    from ToolCalling import mutations

    turn = journal.begin("s", "remember")
    args = {"text": "memory"}
    key, _ = journal.claim(turn, mutations.SEMANTIC, args)
    monkeypatch.setattr(chroma_db, "semantic_memory_db", None)
    assert "unknown" in mutations.reconcile(turn)
    db = Mock()
    db.get.return_value = {"id": key}
    monkeypatch.setattr(chroma_db, "semantic_memory_db", db)
    assert "succeeded" in mutations.reconcile(turn)
    journal.finish(turn, "completed")


def test_receipt_failure_rolls_back_write_and_scratchpad(monkeypatch):
    import pytest
    from Database import local_db, turn_journal as journal
    from ToolCalling import executor
    from Tools import working_memory_tool
    from MemoryManagement.shortterm_memory.scratchpad import scratchpad

    turn_id = journal.begin("rollback", "store")
    monkeypatch.setattr(working_memory_tool, "_get_session_id", lambda: "rollback")
    monkeypatch.setattr(scratchpad, "add_memory_update", Mock())
    monkeypatch.setattr(journal, "record", Mock(side_effect=RuntimeError("receipt failure")))
    with pytest.raises(RuntimeError, match="receipt failure"):
        executor.execute_tool_calls(turn_id=turn_id, native_tool_calls=[{
            "id": "call", "function": {"name": "add_scratchpad_memory_update",
            "arguments": {"memory_type": "working_memory", "key": "test", "value": "value"}}}])
    assert not local_db.get_connection().execute(
        "SELECT id FROM working_memory WHERE session_id='rollback'").fetchone()
    scratchpad.add_memory_update.assert_not_called()
    journal.finish(turn_id, "completed")
