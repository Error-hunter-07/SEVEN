"""
ToolCalling/tool_executor.py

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
import subprocess
import requests
from .permissions import check_permission
from . import execution
from .argument_validator import normalize
from . import tool_execution_service
from .tool_result import ToolResult, failure
from .tool_call_parser import parse_tool_calls
from .tool_catalog import registry
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)

def execute_tool_calls(
    text: str = "",
    native_tool_calls: list = None,
    allowed_tool_names: set[str] | frozenset[str] | None = None,
    turn_id=None,
) -> dict:
    """Returns {tool_call_id: result_string} for native calls, so callers
    can feed real tool output back to the model instead of a placeholder."""
    if execution.budget.get() is None:
        with execution.turn_scope(turn_id=turn_id):
            return execute_tool_calls(text, native_tool_calls, allowed_tool_names, turn_id)
    results = {}
    tag_calls = parse_tool_calls(text) if text else []
    # CHANGED: Local models sometimes emit the same call in both formats.
    # Cache results for this response only, including failures that may have
    # occurred after a side effect. Later iterations may intentionally repeat it.
    seen = {}

    def execute_once(call):
        if allowed_tool_names is not None and call.get("tool") not in allowed_tool_names:
            return failure("DENIED", "Tool unavailable for this step.").encode()
        args = call.get("arguments")
        if call.get("invalid_arguments"):
            return _run_call(call)
        try:
            tool = registry.get_tool(call.get("tool"))
            if tool:
                args = normalize(tool, args)
                call = dict(call, arguments=args)
            key = (call.get("tool"), json.dumps(args, sort_keys=True, allow_nan=False))
        except (TypeError, ValueError, OSError, OverflowError):
            return failure("INVALID_ARGUMENTS", "Invalid tool arguments.").encode()
        if key not in seen:
            tool = registry.get_tool(call.get("tool"))
            # Both wire formats reach this gate before any journal or handler.
            state = execution.budget.get()
            parent = execution.current.get()
            if state.cancelled.is_set():
                return failure("CANCELLED","Turn cancelled").encode()
            if parent:
                parent.check()
            if key in state.refused:
                return failure("DENIED", "Already declined this turn.").encode()
            if state.stopped or (state.remaining <= 0 and not state.extend("Tool call limit")):
                return failure("LIMIT", "Turn call limit reached.").encode()
            state.remaining -= 1
            refusal = check_permission(tool, args, turn_id) if tool else None
            if state.cancelled.is_set():
                return failure("CANCELLED","Turn cancelled").encode()
            if parent:
                parent.check()
            if refusal:
                if refusal.error_code in ("DENIED", "APPROVAL_TIMEOUT"):
                    state.refused.add(key)
                execution.record(tool.name, refusal.error_code.lower())
                seen[key] = refusal.encode()
                return seen[key]
            if tool and tool.execution_policy and not turn_id:
                return failure("MISSING_TURN", "A recorded turn is required.").encode()
            def timed(request):
                return execution.invoke(request, _invoke, turn_id, tool.timeout_seconds)

            if turn_id and tool and tool.execution_policy:
                seen[key] = tool_execution_service.execute(turn_id, call, timed, tool.execution_policy)
            elif tool:
                seen[key] = timed(call).encode()
            else:
                seen[key] = _run_call(call)
            if tool:
                # Report journalled work only after the policy has committed.
                receipt = json.loads(seen[key])
                execution.record(tool.name, receipt["status"], receipt.get("duration_ms"))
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
            "invalid_arguments": not isinstance(args,dict),
        })

    ids = [c["call_id"] for c in api_calls]
    if any(not isinstance(i, str) or not i for i in ids) or len(ids) != len(set(ids)):
        raise ValueError("Missing or duplicate native call ID")
    for call in api_calls:
        result_str = execute_once(call)
        if call.get("call_id"):
            results[call["call_id"]] = result_str
    # Preserve a result for every tagged call as well, so both protocol
    # representations receive the actual result without repeating the action.
    for index, call in enumerate(tag_calls):
        # Native IDs are opaque and may themselves begin with tag-.
        key = f"tag-{index}"
        while key in results:
            key = "_" + key
        results[key] = execute_once(call)

    return results


def _run_call(call: dict) -> str:
    return _invoke(call).encode()


def _invoke(call: dict) -> ToolResult:
    tool_name = call.get("tool")
    if not tool_name:
        return failure("INVALID_TOOL", "No tool name given.")

    tool = registry.get_tool(tool_name)
    if tool is None:
        log.warning("Unknown tool: '%s'", tool_name)
        return failure("UNKNOWN_TOOL", f"Unknown tool: {tool_name}")

    if call.get("invalid_arguments"):
        return failure("INVALID_ARGUMENTS", f"Invalid JSON arguments for {tool_name}.")

    arguments = call.get("arguments") or {}
    if not isinstance(arguments, dict):
        return failure("INVALID_ARGUMENTS", "Expected a JSON object.")

    normalized_args = {
        name: arguments.get(name)
        for name in (tool.parameters or {})
        if name in arguments
    } if tool.parameters else {}

    try:
        context = execution.current.get()
        if context:
            context.check()
        result = tool.func(**normalized_args)
    except (InterruptedError, TimeoutError, subprocess.TimeoutExpired, requests.Timeout) as exc:
        if tool.execution_policy:
            return ToolResult("unknown", "Completion uncertain. Verify before retrying.", error_code="TIMEOUT" if not isinstance(exc, InterruptedError) else "CANCELLED")
        return failure("CANCELLED" if isinstance(exc, InterruptedError) else "TIMEOUT", "Tool stopped.")
    except (TypeError, ValueError) as exc:
        return failure("INVALID_ARGUMENTS", f"Tool failed: {exc}")
    except Exception:
        log.exception("Tool %s failed", tool_name)
        return failure("EXECUTION_ERROR", "Tool failed during execution.")

    if isinstance(result, ToolResult):
        return result
    if result is None or result is False:
        return failure("OPERATION_FAILED", "Tool did not confirm completion.", retryable=True)
    if tool.capability.startswith("extension."):
        return ToolResult("succeeded", "Completed.", data=result)
    if tool.execution_policy:
        return ToolResult("succeeded", "Write confirmed.", record_id=str(result))
    return ToolResult("succeeded", "Completed.", data=result)
