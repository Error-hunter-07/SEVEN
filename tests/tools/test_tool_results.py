import json
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("args", [{"update": True}, {"update": True, "memory_id": "absent"},
                                   {"memory_type": "unsupported"}])
def test_unconfirmed_updates_never_record_success(monkeypatch, args):
    from ToolCalling.tool_executor import _run_call
    from Tools import working_memory_tool as working
    from MemoryManagement.shortterm_memory.scratchpad import scratchpad
    monkeypatch.setattr(working.working_memory_db_client, "update_working_memory", Mock(return_value=False))
    monkeypatch.setattr(scratchpad, "add_memory_update", Mock())
    result = json.loads(_run_call({"tool": "add_scratchpad_memory_update", "arguments":
                                  {"memory_type": "working_memory", "value": "test", **args}}))
    assert result["status"] == "failed" and result["error_code"]
    scratchpad.add_memory_update.assert_not_called()


def test_semantic_write_requires_id(monkeypatch):
    from ToolCalling.tool_executor import _run_call
    from Tools.semantic_memory_tool import semantic_memory
    monkeypatch.setattr(semantic_memory, "store", Mock(side_effect=[None, "confirmed"]))
    call = {"tool": "store_semantic_memory", "arguments": {"text": "I like tea"}}
    assert json.loads(_run_call(call))["status"] == "failed"
    assert json.loads(_run_call(call))["record_id"] == "confirmed"
