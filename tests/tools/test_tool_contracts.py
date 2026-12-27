import json
import uuid
import pytest

from Database.agent import agent_turns_db_client as turns
from Database.memory import working_memory_db_client as wm
from LLMEngine.agent_loop import run_agent_loop
from MemoryManagement.semantic_memory.memory_promotion_policy import is_explicit_request
from SessionManager.session_context import SessionContext
from ToolCalling.tool_executor import execute_tool_calls
from Tools.scratchpad_tool import update_scratchpad_state


def test_defaults_and_unknown_fields():
    ctx = SessionContext(uuid.uuid4().hex)
    tid = turns.create_turn(ctx.session_id, "note")
    args = dict(memory_type="working_memory", key="color", value="blue")
    calls = [{"id": str(i), "function": {"name": "add_scratchpad_memory_update",
              "arguments": obj}} for i, obj in enumerate([args, dict(args, update=False),
                                                           dict(args, extra=1)])]
    with ctx.bind():
        results = execute_tool_calls(native_tool_calls=calls, turn_id=tid)
    assert json.loads(results["0"])["status"] == "succeeded"
    assert results["0"] == results["1"]
    assert json.loads(results["2"])["status"] == "failed"
    assert len(wm.get_all_current_session_working_memory(ctx.session_id)) == 1


def test_invalid_notes_do_not_poison_session():
    with SessionContext("test").bind() as ctx:
        with pytest.raises(ValueError):
            update_scratchpad_state("reflection", "seven_notes", ["invalid"])
        assert ctx.pad.get_seven_notes() == ""


def test_truncated_tag_is_never_executed():
    result = run_agent_loop([], lambda *a, **kw: {
        "text": '<tool_call>{"tool":"demo","arguments":{}}</tool_call>',
        "finish_reason": "length"}, lambda **kw: pytest.fail("truncated write"))
    assert result.status != "completed"


@pytest.mark.parametrize("query", ["Never save this.", "Do you remember my name?", "Is the store open?"])
def test_save_requires_intent(query):
    assert not is_explicit_request(query)
