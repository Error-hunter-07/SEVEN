import json
from unittest.mock import Mock


def test_timeout_and_resume_never_repeat_insert(monkeypatch):
    from Database import local_db
    from Database.agent import agent_turns_db_client as turns, tool_executions_db_client as executions
    from LLMEngine import agent_turn_recovery, agent_turn_service
    from ToolCalling import tool_executor as executor
    from Tools import working_memory_tool

    monkeypatch.setattr(working_memory_tool, "_get_session_id", lambda: "write-test")
    call = {"id": "native", "function": {"name": "add_scratchpad_memory_update",
            "arguments": {"memory_type": "working_memory", "key": "note", "value": "hello"}}}

    def interrupted(query, progress, execute):
        result = execute(text="", native_tool_calls=[call])
        assert json.loads(result["native"])["record_id"]
        assert execute(text="", native_tool_calls=[call]) == result
        raise TimeoutError

    service = agent_turn_service.AgentTurnService("write-test")
    monkeypatch.setattr(service, "_run_turn", interrupted)
    answer = service.ask("save note")
    assert "/resume" in answer and "succeeded" in answer
    assert executions.get_tool_executions(turns.get_interrupted_turn()["id"])[0]["status"] == "succeeded"
    turn = turns.get_interrupted_turn()
    complete = Mock(return_value={"text": "Saved"})
    assert "succeeded" in agent_turn_recovery.resume_turn(turn["id"], complete, Mock())
    assert not complete.call_args.kwargs["use_tools"]
    assert turns.get_interrupted_turn(turn["id"]) is None
    assert local_db.get_connection().execute(
        "SELECT count(*) FROM working_memory WHERE session_id='write-test'").fetchone()[0] == 1


def test_uncertain_external_write_is_not_reissued(monkeypatch):
    from Database import chroma_db
    from Database.agent import agent_turns_db_client as turns, tool_executions_db_client as executions
    from ToolCalling import tool_execution_service as mutations

    turn = turns.create_turn("s", "remember")
    args = {"text": "memory"}
    key, _ = executions.claim_tool_execution(turn, "store_semantic_memory", args)
    monkeypatch.setattr(chroma_db, "semantic_memory_db", None)
    assert "unknown" in mutations.reconcile(turn)
    db = Mock()
    db.get.return_value = {"id": key}
    monkeypatch.setattr(chroma_db, "semantic_memory_db", db)
    assert "succeeded" in mutations.reconcile(turn)
    turns.update_turn_status(turn, "completed")


def test_receipt_failure_rolls_back_write_and_scratchpad(monkeypatch):
    import pytest
    from Database import local_db
    from Database.agent import agent_turns_db_client as turns, tool_executions_db_client as executions
    from ToolCalling import tool_executor as executor
    from Tools import working_memory_tool
    from MemoryManagement.shortterm_memory.scratchpad import scratchpad

    turn_id = turns.create_turn("rollback", "store")
    monkeypatch.setattr(working_memory_tool, "_get_session_id", lambda: "rollback")
    monkeypatch.setattr(scratchpad, "add_memory_update", Mock())
    monkeypatch.setattr(executions, "save_execution_result", Mock(side_effect=RuntimeError("receipt failure")))
    with pytest.raises(RuntimeError, match="receipt failure"):
        executor.execute_tool_calls(turn_id=turn_id, native_tool_calls=[{
            "id": "call", "function": {"name": "add_scratchpad_memory_update",
            "arguments": {"memory_type": "working_memory", "key": "test", "value": "value"}}}])
    assert not local_db.get_connection().execute(
        "SELECT id FROM working_memory WHERE session_id='rollback'").fetchone()
    scratchpad.add_memory_update.assert_not_called()
    turns.update_turn_status(turn_id, "completed")
