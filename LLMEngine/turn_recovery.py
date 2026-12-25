"""Record turns before execution and resume interrupted writes without reissuing tools."""
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


def run(session_id, query, progress_callback, run_turn, execute):
    from Database import turn_journal
    from functools import partial

    try:
        turn_id = turn_journal.begin(session_id, query)
    except Exception:
        log.exception("Could not start durable turn")
        return "Cannot record this turn. No tools were run."
    try:
        answer = run_turn(query, progress_callback,
                           partial(execute, turn_id=turn_id), turn_id)
    except Exception:
        log.exception("Interrupted agent turn %s", turn_id)
        turn_journal.finish(turn_id, "partial")
        if turn_journal.actions(turn_id):
            report = "\n".join(f"{row['name']}: {row['status']}" for row in turn_journal.actions(turn_id))
            return report + f"\nResponse interrupted. Use /resume {turn_id} to check the saved actions."
        return "The local model could not complete this response."
    failures = [row for row in turn_journal.actions(turn_id) if row["status"] != "succeeded"]
    if failures:
        answer = "Unconfirmed actions: " + ", ".join(row["name"] for row in failures) + "\n" + answer
    turn_journal.finish(turn_id, "partial" if any(row["status"] == "unknown" for row in failures)
                        else "completed")
    return answer


def resume_turn(turn_id, request_completion, history_manager):
    """Rebuild the missing response from receipts with all tools disabled."""
    from Database import turn_journal
    from ToolCalling.mutations import reconcile

    turn = turn_journal.interrupted(turn_id)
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
            turn_journal.finish(turn["id"], "completed")
    return (text + "\n" + report).strip()
