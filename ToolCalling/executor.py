"""
ToolCalling/executor.py

Executes tool calls emitted by the LLM. Handles two sources of tool calls:
  1. Tag-based (<tool_call>...</tool_call>) — parsed from the raw
     LLM text output by parser.py. Used as fallback when the model doesn't
     support native OpenAI-style tool calling.
  2. Native API-style (OpenAI function calling format) — returned as a
     structured list in the response. Both formats may appear in one response.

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
    # CHANGED: Local models sometimes emit the same call in both formats.
    # Cache results for this response only, including failures that may have
    # occurred after a side effect. Later iterations may intentionally repeat it.
    seen = {}

    def execute_once(call):
        if allowed_tool_names is not None and call.get("tool") not in allowed_tool_names:
            return f"Tool {call.get('tool')} is unavailable during planning."
        args = call.get("arguments")
        if call.get("invalid_arguments") or not isinstance(args, dict):
            return _run_call(call)
        try:
            key = (call.get("tool"), json.dumps(args, sort_keys=True, allow_nan=False))
        except (TypeError, ValueError):
            return "Invalid tool arguments."
        if key not in seen:
            seen[key] = _run_call(call)
        return seen[key]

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

    for call in api_calls:
        result_str = execute_once(call)
        if call.get("call_id"):
            results[call["call_id"]] = result_str
    # Preserve a result for every tagged call as well, so both protocol
    # representations receive the actual result without repeating the action.
    for index, call in enumerate(tag_calls):
        results[f"tag-{index}"] = execute_once(call)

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
