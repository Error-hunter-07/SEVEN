"""Interactive terminal entry point. Run with python -m LLMEngine.cli."""
from Runtime.application import application
from LLMEngine.terminal_formatter import format_for_display
from GlobalHelpers.logger import get_logger
from LLMEngine.agent_loop import MAX_TOOL_ITERATIONS_PER_TASK

log = get_logger(__name__)


def _show_agent_progress(event) -> None:
    """Show concise task status without printing private model reasoning."""
    if event.status == "planning":
        print(f"\n[Agent] Planning task (maximum {MAX_TOOL_ITERATIONS_PER_TASK} iterations).", flush=True)
    elif event.status == "executing":
        tools = ", ".join(event.tool_names) or "planned step"
        print(f"[Agent] Iteration {event.iteration}/{MAX_TOOL_ITERATIONS_PER_TASK}: {tools}", flush=True)
    elif event.status == "reviewing":
        print(f"[Agent] Iteration {event.iteration}/{MAX_TOOL_ITERATIONS_PER_TASK}: checking tool results", flush=True)
    elif event.status == "complete":
        print(f"[Agent] Task finished after {event.iteration} tool iteration(s).", flush=True)
    elif event.status in ("partial", "failed", "cancelled"):
        print(f"[Agent] Turn {event.status}.", flush=True)
    elif event.status == "iteration_limit":
        print("[Agent] Iteration limit reached; summarizing verified progress.", flush=True)


# ---------------------------------------------------------------------------
# /sleep command handler
# ---------------------------------------------------------------------------

def _handle_sleep(arg: str) -> None:
    """
    Handle /sleep [N | status].

    /sleep          → run up to MAX_BATCHES_PER_SLEEP sessions
    /sleep N        → run up to N sessions (N must be a positive integer)
    /sleep status   → print pending session count, do not process anything
    """
    try:
        from KnowledgeGraph.sleep_scheduler import run_sleep_cycle
        from KnowledgeGraph.memory_selector import get_queue_status
        from KnowledgeGraph.constants import MAX_BATCHES_PER_SLEEP
    except ImportError as e:
        print(f"[Sleep] KnowledgeGraph package not available: {e}")
        return

    arg = arg.strip().lower()

    # /sleep status
    if arg == "status":
        try:
            total, pending = get_queue_status()
            if pending < 0:
                print("[Sleep] Could not read queue status (DB error).")
            elif pending == 0:
                print(f"[Sleep] Queue is empty — knowledge graph is up to date. ({total} sessions total)")
            else:
                print(f"[Sleep] {pending} session(s) pending / {total} total in queue.")
        except Exception as e:
            print(f"[Sleep] Error reading queue status: {e}")
        return

    # /sleep N
    max_batches = MAX_BATCHES_PER_SLEEP
    if arg:
        try:
            n = int(arg)
            if n <= 0:
                print(f"[Sleep] N must be a positive integer, got {n!r}.")
                return
            max_batches = n
        except ValueError:
            print(f"[Sleep] Unknown argument {arg!r}. Usage: /sleep | /sleep N | /sleep status")
            return

    # Run the pipeline
    try:
        run_sleep_cycle(max_batches=max_batches, batch_size=1, print_progress=True)
    except Exception as e:
        log.exception("_handle_sleep: unhandled error during sleep cycle.")
        print(f"[Sleep] Error during sleep cycle: {e}")


# ---------------------------------------------------------------------------
# Main REPL
# ---------------------------------------------------------------------------

def run() -> None:
    # Only terminal input can grant authority in this session.
    from ToolCalling.approval import Grants, cli_prompt
    grants = Grants()
    with application() as service:
        try:
            while True:
                query = input("You: ")
                command = query.strip()
                if command.lower() == "/stop":
                    break
                if command == "/jobs" or command.startswith("/jobs retry "):
                    from Database.jobs import durable_jobs_db_client as jobs
                    if command == "/jobs":
                        print(jobs.dead_jobs() or "No dead-letter jobs.")
                    else:
                        print("Requeued" if jobs.requeue_dead_job(command[12:].strip()) else "No matching dead job")
                    continue
                if command.lower().startswith("/sleep"):
                    _handle_sleep(command[len("/sleep"):].strip())
                    continue
                if command.split(maxsplit=1)[:1] == ["/resume"]:
                    answer = service.resume(command[7:].strip() or None, previous_session=True)
                else:
                    if command == "/permissions":
                        entries = grants.entries()
                        for row in entries:
                            print(row["tool"], row["target"], row["scope"])
                        print(f"{len(entries)} grants. Use /permissions reset to clear.")
                        continue
                    if command == "/permissions reset":
                        grants.reset()
                        print("Cleared all tool grants.")
                        continue
                    with grants.bind(cli_prompt):
                        answer = service.ask(query, progress_callback=_show_agent_progress)
                print("\nAssistant:")
                print(format_for_display(answer))
        except (EOFError, KeyboardInterrupt):
            print("\nClosing session.")


if __name__ == "__main__":
    run()
