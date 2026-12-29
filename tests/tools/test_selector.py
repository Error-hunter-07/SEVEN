"""Routing contracts independent of the live model."""
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry


def test_memory_and_budget():
    tools = registry.list_tools()
    assert "store_semantic_memory" in select("remember", tools, explicit=True)
    assert "store_semantic_memory" not in select("store_semantic_memory", tools)
    assert "search_episodic_memory" in select("last conversation", tools)
    assert not select("last conversation", tools, budget=0)
    assert len(select("remember", tools, limit=1)) == 1
