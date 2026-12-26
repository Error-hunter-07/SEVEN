"""
Tools/working_memory_tool.py

LLM-facing bridge to the working memory SQLite layer. The LLM never touches
the database directly — it calls these functions through tool_calls.

Two tools are exposed to the LLM:
  1. add_scratchpad_memory_update  — insert or update a working memory entry
     (the LLM-facing name is historical; this writes to working_memory, not
     the scratchpad — the scratchpad just tracks the audit trail)
  2. get_working_memory / get_all_working_memory_current_session — read back

Internal functions (insert_working_memory, update_working_memory) are called
by other modules too (session_lifecycle, reflection consolidation) and are
NOT directly exposed to the LLM via the tool registry.
"""

import json
from Database.local_db import after_commit
import Database.memory.working_memory_db_client as working_memory_db_client
from GlobalHelpers.logger import get_session_id
import Tools.scratchpad_tool as scratchpad_tool
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


def _get_session_id():
    sid = get_session_id()
    if sid == "no-session":
        raise RuntimeError("No active session")
    return sid


def insert_working_memory(memory_type, key, value, priority=0.5,relevance=0.5, source=None, tags=None):
    result = working_memory_db_client.insert_working_memory(
        _get_session_id(),
        memory_type,
        key,
        value,
        priority,
        relevance,
        source,
        tags
    )
    if result:
        after_commit(lambda: scratchpad_tool.add_scratchpad_tool_output(
            "insert_working_memory", f"Inserted working memory ID: {result}"))
    return result


def get_working_memory():
    curr_working_memory = working_memory_db_client.get_working_memory(
        _get_session_id()
    )
    scratchpad_tool.add_scratchpad_tool_output(
        "get_working_memory",
        "Latest working memory row retrieved successfully."
    )
    return curr_working_memory


def get_all_working_memory_current_session():
    all_working_memory = working_memory_db_client.get_all_current_session_working_memory(
        _get_session_id()
    )
    scratchpad_tool.add_scratchpad_tool_output(
        "get_all_working_memory",
        "Retrieved all working memory for current session."
    )
    return all_working_memory


def update_working_memory(memory_id, key=None, value=None, priority=None,
                           relevance=None, expires_at=None, source=None, tags=None):
    if not memory_id:
        raise ValueError("An update requires a memory_id.")

    success = working_memory_db_client.update_working_memory(
        memory_id, key, value, priority, relevance, expires_at, source, tags,
        session_id=_get_session_id()
    )
    if success:
        after_commit(lambda: scratchpad_tool.add_scratchpad_tool_output(
            "update_working_memory", f"Updated working memory ID: {memory_id}"))
    return success

def add_scratchpad_memory_update_flat(memory_type, key=None, value=None,
                                       priority=None, relevance=None,
                                       source=None, tags=None,
                                       memory_id=None, update=False):
    from ToolCalling.tool_result import failure
    if memory_type != "working_memory" or not isinstance(update, bool):
        raise ValueError("Expected working_memory and a boolean update flag.")
    tags = tags.split(",") if isinstance(tags, str) else tags
    if update:
        if not update_working_memory(memory_id, key, value, priority, relevance,
                                     source=source, tags=tags):
            return failure("UPDATE_FAILED", "No working memory update was confirmed.")
        result = memory_id
    else:
        result = insert_working_memory(memory_type, key, value,
                                       0.5 if priority is None else priority,
                                       0.5 if relevance is None else relevance, source, tags)
        if not result:
            return failure("INSERT_FAILED", "Working memory insert failed.", True)

    def record_update():
        from MemoryManagement.shortterm_memory.scratchpad import active_pad
        active_pad.get().add_memory_update(memory_type, str(value), update)
        scratchpad_tool.add_scratchpad_tool_output(
            "add_scratchpad_memory_update", f"Saved working memory ID: {result}")

    after_commit(record_update)
    return result


def add_scratchpad_memory_update(memory_type, data, update=False):
    """Legacy JSON input uses the same validation and result contract."""
    return add_scratchpad_memory_update_flat(memory_type, update=update, **json.loads(data))
