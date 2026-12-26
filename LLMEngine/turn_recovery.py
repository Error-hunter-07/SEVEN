"""Record turns before execution and resume interrupted writes without reissuing tools."""
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


def run(session_id, query, progress_callback, run_turn, execute):
    from Database.agent import agent_turns_db_client as turns, tool_executions_db_client as executions
    from functools import partial

    try:
        turn_id = turns.create_turn(session_id, query)
    except Exception:
        log.exception("Could not start durable turn")
        return "Cannot record this turn. No tools were run."
    try:
        answer = run_turn(query, progress_callback,
                           partial(execute, turn_id=turn_id), turn_id)
    except Exception:
        log.exception("Interrupted agent turn %s", turn_id)
        turns.update_turn_status(turn_id, "partial")
        if executions.get_tool_executions(turn_id):
            report = "\n".join(f"{row['name']}: {row['status']}" for row in executions.get_tool_executions(turn_id))
            return report + f"\nResponse interrupted. Use /resume {turn_id} to check the saved actions."
        return "The local model could not complete this response."
    failures = [row for row in executions.get_tool_executions(turn_id) if row["status"] != "succeeded"]
    if failures:
        answer = "Unconfirmed actions: " + ", ".join(row["name"] for row in failures) + "\n" + answer
    turns.update_turn_status(turn_id, "partial" if any(row["status"] == "unknown" for row in failures)
                        else "completed")
    return answer


def resume_turn(turn_id, request_completion, history_manager):
    """Rebuild the missing response from receipts with all tools disabled."""
    from Database.agent import agent_turns_db_client as turns, tool_executions_db_client as executions
    from ToolCalling.tool_execution_service import reconcile

    turn = turns.get_interrupted_turn(turn_id)
    if not turn:
        return "No interrupted write to resume."
    report = reconcile(turn["id"])
    messages = [{"role": "system", "content": "Summarize the recorded actions. Never claim unverified success."},
                {"role": "user", "content": turn["query"] + "\nRecorded outcomes:\n" + report}]
    try:
        text = request_completion(messages, use_tools=False).get("text", "").strip()
    except Exception:
        log.exception("Could not synthesize interrupted turn")
        text = ""
    if text:
        history_manager.append_message({"role": "user", "content": turn["query"]})
        history_manager.append_message({"role": "assistant", "content": text + "\n" + report})
        if ": unknown" not in report:
            turns.update_turn_status(turn["id"], "completed")
    return (text + "\n" + report).strip()
