"""Small reproducible intent fixtures, including non-task and follow-up input."""
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry
import pytest


@pytest.mark.parametrize("query,expected", [
    ("what time is it in Tokyo?", "get_datetime"),
    ("अभी समय क्या है", "get_datetime"),
    ("what is 45 * 8", "calculate"),
    ("convert 30 kg to lb", "convert_units"),
    ("show hardware specs", "get_system_info"),
    ("RAM usage", "get_system_usage"),
    ("बैटरी कैसी है", "get_battery_status"),
    ("show disk space", "get_disk_usage"),
    ("we talked yesterday", "search_episodic_memory"),
    ("what do you remember about my preferences", "search_semantic_memory"),
    ("who is connected to me", "query_knowledge_graph"),
    ("my name is Sam", "add_scratchpad_memory_update"),
])
def test_selection(query, expected):
    assert expected in select(query, registry.list_tools())


def test_followup_and_no_task():
    tools = registry.list_tools()
    assert "get_datetime" in select("and in Delhi instead?", tools, previous="what time in Paris?")
    assert select("hello", tools) == {"get_scratchpad_state", "update_scratchpad_state"}
