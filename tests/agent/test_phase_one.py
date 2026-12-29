import uuid
from unittest.mock import Mock

import pytest
from Database import local_db
from Database.sessions import session_turns_db_client as raw
from LLMEngine import agent_turn_service as agent
from SessionManager.session_ownership import exclusive_owner


def test_service_isolation_and_failed_answer():
    first = agent.AgentTurnService(uuid.uuid4().hex, Mock(return_value={"text": "first answer"}))
    second = agent.AgentTurnService(uuid.uuid4().hex, Mock(return_value={"text": ""}))
    first.ask("private marker")
    second_result = second.ask_result("hello")
    assert second_result.status == "failed"
    assert "private marker" not in str(second.complete.call_args)
    assert not raw.get_turns(second.session_id)
    assert not local_db.get_connection().execute(
        "SELECT 1 FROM durable_jobs WHERE payload LIKE ?", ("%" + second.session_id + "%",)
    ).fetchone()
    assert first.context.pad is not second.context.pad


def test_persistence_failure_returns_warning_and_rolls_back(monkeypatch):
    service = agent.AgentTurnService(uuid.uuid4().hex, Mock(return_value={"text": "answer"}))
    monkeypatch.setattr(agent.extraction_worker, "queue_turn", Mock(side_effect=OSError))
    result = service.ask_result("question")
    assert result.persistence_status == "unsaved" and "answer" in result.text
    assert not raw.get_turns(service.session_id)
    assert not service.pending_chunk


def test_single_owner():
    with exclusive_owner():
        with pytest.raises(RuntimeError):
            with exclusive_owner():
                pytest.fail("overlapping owner")



def test_explicit_memory_requires_confirmation():
    complete = Mock(return_value={"text": "I saved it."})
    service = agent.AgentTurnService(uuid.uuid4().hex, complete)
    result = service.ask_result("Remember that I like apples.")
    assert result.status == "partial"
    assert "I saved it" not in result.text
    assert complete.call_count == 2
    # Explicit writes stay eligible without exposing the full catalog.
    assert "store_semantic_memory" in complete.call_args.kwargs["allowed_tool_names"]



def test_retry_clears_only_same_planning_denial():
    def read(key):
        return {"id": key, "function": {"name": "get_scratchpad_state", "arguments": {}}}
    for extra, expected in [([], "completed"), ([{"id": "other", "function": {
            "name": "search_semantic_memory", "arguments": {"query": "another request"}}}], "partial")]:
        complete = Mock(side_effect=[
            {"native_calls": [read("planning")] + extra},
            {"native_calls": [read("retry")]},
            {"text": "Done"},
        ])
        service = agent.AgentTurnService(uuid.uuid4().hex, complete)
        assert service.ask_result("check").status == expected
