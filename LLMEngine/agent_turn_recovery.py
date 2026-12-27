"""Reconcile persistent writes and recover an interrupted response."""
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


def resume_turn(turn_id, request_completion, history_manager, session_id=None):
    """Rebuild the missing response from receipts with all tools disabled."""
    from Database.agent import agent_turns_db_client as turns
    from ToolCalling.tool_execution_service import reconcile

    turn = turns.get_interrupted_turn(turn_id, session_id)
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
