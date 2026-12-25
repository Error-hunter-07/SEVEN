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
import Database.working_memory_db_client as working_memory_db_client
import Runtime.process_manager as process_manager
import Tools.scratchpad_tool as scratchpad_tool
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


def _get_session_id():
    return process_manager.ProcessManager.get_instance().get_session_id()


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
    scratchpad_tool.add_scratchpad_tool_output(
        "insert_working_memory",
        f"Inserted working memory key='{key}' type='{memory_type}' result={result}"
    )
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
        memory_id, key, value, priority, relevance, expires_at, source, tags
    )
    scratchpad_tool.add_scratchpad_tool_output(
        "update_working_memory",
        f"Updated working memory ID: {memory_id}" if success
        else f"FAILED to update working memory ID: {memory_id} (no matching row)"
    )
    return success

def add_scratchpad_memory_update_flat(memory_type, key=None, value=None,
                                       priority=None, relevance=None,
                                       source=None, tags=None,
                                       memory_id=None, update=False):
    from ToolCalling.results import failure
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

    import MemoryManagement.shortterm_memory.scratchpad as scratchpad_module
    scratchpad_module.scratchpad.add_memory_update(memory_type, str(value), update)
    scratchpad_tool.add_scratchpad_tool_output(
        "add_scratchpad_memory_update",
        f"Memory {'update' if update else 'insert'} completed for type='{memory_type}' key='{key}'"
    )
    return result


def add_scratchpad_memory_update(memory_type, data, update=False):
    try:
        data_parsed = json.loads(data)
    except json.JSONDecodeError as e:
        log.warning("add_scratchpad_memory_update: invalid JSON in data — %s", e)
        scratchpad_tool.add_scratchpad_tool_output(
            "add_scratchpad_memory_update",
            f"FAILED — invalid JSON: {e}"
        )
        return

    if memory_type == "working_memory" and not update:
        insert_working_memory(
            memory_type=memory_type,
            key=data_parsed.get("key"),
            value=data_parsed.get("value"),
            priority=data_parsed.get("priority", 0.5),
            relevance=data_parsed.get("relevance", 0.5),
            source=data_parsed.get("source"),
            tags=data_parsed.get("tags")
        )
    elif memory_type == "working_memory" and update:
        update_working_memory(
            memory_id=data_parsed.get("memory_id"),
            key=data_parsed.get("key"),
            value=data_parsed.get("value"),
            priority=data_parsed.get("priority"),
            relevance=data_parsed.get("relevance"),
            expires_at=data_parsed.get("expires_at"),
            source=data_parsed.get("source"),
            tags=data_parsed.get("tags")
        )

    import MemoryManagement.shortterm_memory.scratchpad as scratchpad_module
    scratchpad_module.scratchpad.add_memory_update(memory_type, data, update)
    scratchpad_tool.add_scratchpad_tool_output(
        "add_scratchpad_memory_update",
        f"Memory {'update' if update else 'insert'} completed for type='{memory_type}'"
    )


# def delete_working_memory(memory_id):
#     working_memory_db_client.delete_working_memory(memory_id)
#     scratchpad_tool.add_scratchpad_tool_output(f"Deleted working memory with ID: {memory_id}")