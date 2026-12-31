"""Canonical validated arguments shared by dispatch and repetition accounting."""
import inspect
import json
from functools import lru_cache
from typing import Any
from pydantic import ConfigDict, create_model
from .tool_schema import build_tool_schema


@lru_cache(maxsize=128)
def _model(func, parameters):
    props = build_tool_schema(dict(parameters), func)["properties"]
    signature = inspect.signature(func)
    types = {"boolean": bool, "integer": int, "number": float, "string": str,
             "array": list, "object": dict}
    fields = {}
    for name, spec in props.items():
        default = signature.parameters[name].default
        kind = types.get(spec.get("type"), Any)
        if default is None:
            kind = kind | None
        fields[name] = (kind, ... if default is inspect.Parameter.empty else default)
    return create_model("ToolArguments", __config__=ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, str_max_length=8000), **fields)


def normalize(tool, args):
    if not isinstance(args, dict):
        raise ValueError("Expected argument object")
    values = _model(tool.func, tuple(tool.parameters.items())).model_validate(args).model_dump()
    if tool.name == "add_scratchpad_memory_update":
        if values["update"]:
            if not values["memory_id"] or not any(values[k] is not None for k in
                    ("key", "value", "priority", "relevance", "tags", "source")):
                raise ValueError("Missing update target or changes")
        else:
            if not all((values[k] or "").strip() for k in ("key", "value")) or values["memory_id"]:
                raise ValueError("Insert requires key and value")
            for key in ("priority", "relevance"):
                if values[key] is None:
                    values[key] = 0.5
    for key in ("importance", "priority", "relevance"):
        if values.get(key) is not None and not 0 <= values[key] <= 1:
            raise ValueError("Score outside range")
    for key in ("k", "limit"):
        if key in values and not 1 <= values[key] <= 10:
            raise ValueError("Invalid result limit")
    if "before_id" in values and not 0 <= values["before_id"] < 2**63:
        raise ValueError("Invalid pagination cursor")
    if values.get("within_days") is not None and values["within_days"] < 1:
        raise ValueError("Invalid date range")
    mode = values.get("mode")
    if mode not in (None, "recent", "oldest", "semantic", "by_session"):
        raise ValueError("Invalid browse mode")
    if (mode == "semantic" and not values["query"]) or (mode == "by_session" and not values["session_id"]):
        raise ValueError("Missing browse filter")
    if tool.name == "store_semantic_memory":
        if values["polarity"] not in ("positive", "neutral", "negative") or values["category"] not in (
                "identity", "education", "interests", "goals", "preferences", "experience", "relationships", "other"):
            raise ValueError("Invalid fact classification")
    # Domain constraints run before the prompt, including OS target allowlists.
    if getattr(tool, "validate", None):
        tool.validate(tool.name, values)
    return values


def signature(call):
    from .tool_catalog import registry
    fn = call.get("function", call)
    name = fn.get("name") if "function" in call else fn.get("tool")
    args = fn.get("arguments", {})
    try:
        if isinstance(args, str):
            args = json.loads(args)
        tool = registry.get_tool(name)
        if tool:
            args = normalize(tool, args)
    except (ValueError, TypeError):
        pass
    return json.dumps([name, args], sort_keys=True, default=str)
