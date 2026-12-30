"""Integration checks cover redaction, reselection and real durable receipts."""
import json
from uuid import uuid4
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry
from ToolCalling.permissions import approver
from ToolCalling.tool_executor import execute_tool_calls
from LLMEngine.agent_loop import run_agent_loop
from Database.agent import agent_turns_db_client as turns
from Tools.productivity import list_items


def test_followup_read_and_redaction():
    tools = registry.list_tools()
    def route(names):
        return select("list workspace", tools, completed=names)
    initial = route(())
    assert "read_file" not in initial
    outputs = iter([{"text":"plan"}, {"native_calls":[{"id":"a","function":{
        "name":"list_directory","arguments":"{}"}}]}, {"text":"done"}])
    exposed = []
    progress = []

    def model(messages, **kwargs):
        exposed.append(kwargs["allowed_tool_names"])
        return next(outputs)

    def dispatch(**kwargs):
        assert kwargs["allowed_tool_names"] == exposed[-1]
        return {"a":json.dumps({"status":"succeeded","data":"private file name"})}

    run_agent_loop([], model, dispatch, task_tools=initial, reselect=route, on_progress=progress.append)
    assert "read_file" in exposed[-1] and "create_file" not in exposed[-1]
    assert "private file name" not in str(progress)


def test_task_journal_replay():
    marker = uuid4().hex
    turn = turns.create_turn(uuid4().hex, "task")
    token = approver.set(lambda req: True)
    try:
        for _ in range(2):
            results = execute_tool_calls(turn_id=turn, allowed_tool_names={"create_task"},
                native_tool_calls=[{"id":"t","function":{"name":"create_task","arguments":{"text":marker}}}])
            assert json.loads(results["t"])["status"] == "succeeded"
        assert len(list_items(marker)) == 1
    finally:
        approver.reset(token)
