"""Route journaled calls through the policy registered for each tool."""

import json

from Database import local_db
from Database.agent import tool_executions_db_client as executions

from .tool_catalog import registry
from .tool_result import ToolResult


def _record(key, result):
    executions.save_execution_result(key, result.status, result.encode())


def execute(turn_id, call, invoke, policy):
    # Keep raw operating-system targets out of persistent execution metadata.
    from .execution_policies.external import ExternalAction

    arguments = call["arguments"]
    if isinstance(policy, ExternalAction):
        import hashlib

        arguments = {
            "digest": hashlib.sha256(
                json.dumps(arguments, sort_keys=True).encode()
            ).hexdigest()
        }
    from .execution import step_id

    if step_id.get() is not None:
        arguments = {"step": step_id.get(), "arguments": arguments}
    key, previous = executions.claim_tool_execution(turn_id, call["tool"], arguments)
    if previous:
        return (
            previous["result"]
            or ToolResult(
                "unknown", "Check interrupted write before retrying."
            ).encode()
        )

    def save(outcome):
        # Keep private reads and test output out of the durable write journal.
        from dataclasses import replace

        if call["tool"] in {"run_routine", "run_tests"}:
            outcome = replace(outcome, data=None)
        _record(key, outcome)

    result = policy.execute(key, turn_id, lambda: invoke(call), save)
    return result.encode()


def reconcile(turn_id):
    outcomes = []
    for action in executions.get_tool_executions(turn_id):
        if action["status"] in {"running", "pending", "unknown"}:
            tool = registry.get_tool(action["name"])
            if action["status"] == "pending":
                result = ToolResult("failed", "Write was not committed.")
            elif tool and tool.execution_policy:
                result = tool.execution_policy.reconcile(action["id"])
            else:
                result = ToolResult("unknown", "Missing recovery policy.")
            with local_db.atomic_transaction():
                _record(action["id"], result)
        else:
            result = ToolResult(**json.loads(action["result"]))
        outcomes.append(
            f"{action['name']}: {result.status} {result.record_id or ''}".strip()
        )
    return "\n".join(outcomes)
