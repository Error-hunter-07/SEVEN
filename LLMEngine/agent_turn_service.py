"""Coordinate a single interactive session and its durable turn records."""
from functools import partial

from Database.agent import agent_turns_db_client as turns, tool_executions_db_client as executions
from Database.sessions import active_sessions_db_client
from GlobalHelpers.logger import get_logger
from LLMEngine import agent_turn_recovery, history_manager
from LLMEngine.agent_loop import MAX_TOOL_ITERATIONS_PER_TASK, run_agent_loop
from LLMEngine.llm_client import request_completion
from LLMEngine.workers import extraction_worker, chunk_summary_worker
import MemoryManagement.shortterm_memory.scratchpad as scratchpad_state
from PromptBuilder import prompt_builder
from ToolCalling import tool_executor

log = get_logger(__name__)
CHUNK_INTERVAL_TURNS = 5


def run_recorded_turn(session_id, query, progress_callback, run_turn, execute):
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
    # Preserve the loop outcome in the durable journal when available.
    status = "partial" if failures else "completed"
    turns.update_turn_status(turn_id, status)
    return answer


class AgentTurnService:
    def __init__(self, session_id, complete=request_completion):
        self.session_id = session_id
        self.complete = complete
        self.pending_chunk = []

    def ask(self, query, progress_callback=None):
        return run_recorded_turn(self.session_id, query, progress_callback,
                                 self._run_turn, tool_executor.execute_tool_calls)

    def resume(self, turn_id=None):
        return agent_turn_recovery.resume_turn(turn_id, self.complete, history_manager)

    def _run_turn(self, query, progress_callback, execute_tools, turn_id):
        history_manager.set_system_message(prompt_builder.SYSTEM_PROMPT)

        # CHANGED: Keep the query separate from retrieved memory in history.
        # The request budgeter attaches the memory that fits each iteration.
        scratchpad_state.scratchpad.begin_task(query)
        dynamic_context = prompt_builder.build_dynamic_context(query)
        user_message = {"role": "user", "content": query}

        # The task loop owns the iteration policy. This callback records progress
        # in scratchpad/logs and forwards safe status events to the CLI.

        def _record_progress(event):
            try:
                scratchpad_state.scratchpad.record_agent_progress(
                    iteration=event.iteration, status=event.status, action=event.action,
                    tool_names=event.tool_names, results=event.result_summaries,
                )
                log.info(
                    "Agent task progress: iteration=%d/%d status=%s action=%s tools=%s results=%s",
                    event.iteration, MAX_TOOL_ITERATIONS_PER_TASK, event.status,
                    event.action, ", ".join(event.tool_names) or "none",
                    " | ".join(event.result_summaries)[:1200] or "none",
                )
            except Exception:
                log.exception("Could not record agent progress in scratchpad/logs.")
            if progress_callback is not None:
                progress_callback(event)

        request_messages = history_manager.get_trimmed_history() + [user_message]

        def complete(messages, **kwargs):
            return self.complete(messages, memory_context=dynamic_context,
                                 current_index=len(request_messages) - 1, **kwargs)

        loop_result = run_agent_loop(
            initial_messages=request_messages, complete=complete,
            execute_tools=execute_tools,
            on_progress=_record_progress, max_iterations=MAX_TOOL_ITERATIONS_PER_TASK,
        )
        parsed_response = loop_result.final_text

        # Commit only after the bounded loop has a final response.
        history_manager.append_message(user_message)
        for message in loop_result.history_messages:
            history_manager.append_message(message)

        tool_summary = " ".join(f"[Called {name}]" for name in loop_result.tool_names)
        full_assistant_activity = f"{parsed_response} {tool_summary}".strip()

        from Database import local_db
        try:
            # The turn and extraction batch advance together. A scheduling
            # failure cannot hide the response or leave a half-written turn.
            with local_db.atomic_transaction():
                if not active_sessions_db_client.record_completed_turn(self.session_id, (query, parsed_response)):
                    raise RuntimeError("Could not persist completed turn")
                if all(row["status"] == "succeeded" for row in executions.get_tool_executions(turn_id)):
                    extraction_worker.queue_turn(self.session_id, query, full_assistant_activity)
        except Exception:
            log.exception("Could not commit turn and extraction for %s", self.session_id)
            # Preserve the conversation when background scheduling fails.
            active_sessions_db_client.record_completed_turn(self.session_id, (query, parsed_response))

        self.pending_chunk.append((query, full_assistant_activity))
        try:
            turn_count = active_sessions_db_client.get_turn_count(self.session_id)
            if turn_count > 0 and turn_count % CHUNK_INTERVAL_TURNS == 0 and self.pending_chunk:
                chunk_summary_worker.queue_chunk(
                    self.session_id, list(self.pending_chunk),
                    reflect=True, goal=scratchpad_state.scratchpad.get_current_goal(),
                    last_error=scratchpad_state.scratchpad.get_last_error(),
                    turn_count=turn_count,
                )
                self.pending_chunk.clear()
        except Exception:
            log.exception("Failed to queue rolling chunk summary (non-fatal).")

        try:
            active_sessions_db_client.save_full_conversation(
                self.session_id, history_manager.get_full_history()
            )
        except Exception:
            log.exception("Failed to save full_conversation backup (non-fatal).")

        return parsed_response

    def flush_pending_chunk(self, timeout: float = 120.0) -> bool:
        """Summarize remaining partial turns and wait for chunk persistence."""
        if self.pending_chunk:
            chunk_summary_worker.queue_chunk(
                self.session_id, list(self.pending_chunk),
                turn_count=active_sessions_db_client.get_turn_count(self.session_id),
            )
            self.pending_chunk.clear()
        return chunk_summary_worker.flush_and_wait(timeout=timeout)
