"""
ToolCalling/executor.py

Executes tool calls emitted by the LLM. Handles two sources of tool calls:
  1. Tag-based (<tool_call>...</tool_call>) — parsed from the raw
     LLM text output by parser.py. Used as fallback when the model doesn't
     support native OpenAI-style tool calling.
  2. Native API-style (OpenAI function calling format) — returned as a
     structured list in the response. These take priority.

For native calls, returns {tool_call_id: result_string}. For tag-based calls,
returns results under tag-N keys so the bounded loop can pass them to the
next model decision without inventing native tool-call IDs.

All tool results are truncated to 2000 chars to prevent prompt overflow.
"""

import json
from .parser import parse_tool_calls
from .register import registry
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)

def execute_tool_calls(
    text: str = "",
    native_tool_calls: list = None,
    allowed_tool_names: set[str] | frozenset[str] | None = None,
) -> dict:
    """Returns {tool_call_id: result_string} for native calls, so callers
    can feed real tool output back to the model instead of a placeholder."""
    results = {}
    tag_calls = parse_tool_calls(text) if text else []

    api_calls = []
    for tc in (native_tool_calls or []):
        fn = tc.get("function", {})
        name = fn.get("name", "")
        args_raw = fn.get("arguments", "{}")
        call_id = tc.get("id", "")
        if not name:
            continue
        try:
            args = json.loads(args_raw) if isinstance(args_raw, str) else args_raw
        except json.JSONDecodeError:
            args = None
        api_calls.append({
            "tool": name,
            "arguments": args,
            "call_id": call_id,
            "invalid_arguments": args is None,
        })

    for index, call in enumerate(tag_calls):
        if allowed_tool_names is not None and call.get("tool") not in allowed_tool_names:
            results[f"tag-{index}"] = f"Tool {call.get('tool')} is unavailable during planning."
        else:
            results[f"tag-{index}"] = _run_call(call)
    for call in api_calls:
        if allowed_tool_names is not None and call.get("tool") not in allowed_tool_names:
            result_str = f"Tool {call.get('tool')} is unavailable during planning."
        else:
            result_str = _run_call(call)
        if call.get("call_id"):
            results[call["call_id"]] = result_str

    return results


def _run_call(call: dict) -> str:
    tool_name = call.get("tool")
    if not tool_name:
        return "No tool name given."

    tool = registry.get_tool(tool_name)
    if tool is None:
        log.warning("Unknown tool: '%s'", tool_name)
        return f"Unknown tool: {tool_name}"

    if call.get("invalid_arguments"):
        return f"Invalid JSON arguments for {tool_name}."

    arguments = call.get("arguments") or {}
    if not isinstance(arguments, dict):
        return f"Invalid arguments for {tool_name}: expected a JSON object."

    normalized_args = {
        name: arguments.get(name)
        for name in (tool.parameters or {})
        if name in arguments
    } if tool.parameters else {}

    try:
        result = tool.func(**normalized_args)
    except Exception as e:
        log.exception("Tool '%s' failed with args %s", tool_name, normalized_args)
        return f"Tool {tool_name} failed: {e}"

    if result is None:
        return "Done."
    if isinstance(result, (dict, list)):
        return json.dumps(result, default=str)[:2000]
    return str(result)[:2000]
