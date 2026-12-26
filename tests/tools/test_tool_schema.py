def test_tool_schema_only_requires_parameters_without_defaults():
    from ToolCalling.tool_schema import build_tool_schema

    def sample(required, optional="default"):
        return required, optional

    schema = build_tool_schema({"required": "str", "optional": "str"}, sample)

    assert schema["required"] == ["required"]


def test_tool_schema_preserves_array_and_object_types():
    from typing import Any
    from ToolCalling.tool_schema import build_tool_schema

    def sample(items: list[str], metadata: dict[str, int], value: Any = None):
        return items, metadata, value

    schema = build_tool_schema({
        "items": "list - values",
        "metadata": "dict - metadata",
        "value": "any - JSON value",
    }, sample)

    assert schema["properties"]["items"] == {
        "type": "array", "items": {"type": "string"}, "description": "list - values"
    }
    assert schema["properties"]["metadata"]["type"] == "object"
    assert "type" not in schema["properties"]["value"]
    assert schema["required"] == ["items", "metadata"]
