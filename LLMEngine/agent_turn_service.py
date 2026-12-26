"""Coordinate a single interactive session and its durable turn records."""
from functools import partial

from Database.agent import agent_turns_db_client as turns, tool_executions_db_client as executions
from Database.sessions import active_sessions_db_client
from GlobalHelpers.logger import get_logger
from LLMEngine import agent_turn_recovery, history_manager
from LLMEngine.agent_loop import MAX_TOOL_ITERATIONS_PER_TASK, run_agent_loop
from LLMEngine.llm_client import request_completion
from LLMEngine.workers import extraction_worker, chunk_summary_worker
from dataclasses import dataclass
from SessionManager.session_context import SessionContext
from Database import local_db
from LLMEngine.agent_loop import AgentProgress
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


@dataclass(frozen=True)
class TurnResult:
    turn_id: str
    session_id: str
    status: str
    text: str
    persistence_status: str
    actions: tuple = ()
    warnings: tuple = ()


class AgentTurnService:
    def __init__(self, session_id, complete=request_completion):
        self.session_id = session_id
        self.complete = complete
        self.pending_chunk = []

        self.context = SessionContext(session_id)

    def ask(self, query, progress_callback=None):
        return self.ask_result(query, progress_callback).text

    def ask_result(self, query, progress_callback=None):
        with self.context.turn_lock, self.context.bind():
            result = self._record(query, progress_callback)
            if progress_callback:
                try:
                    progress_callback(AgentProgress(self.context.pad.state["execution"]["agent_iteration"],
                        "complete" if result.status == "completed" else result.status, result.status))
                except Exception:
                    log.exception("Progress callback failed")
            return result

    def _record(self, query, progress):
        try:
            tid = turns.create_turn(self.session_id, query)
        except Exception:
            log.exception("Journal unavailable")
            return TurnResult("", self.session_id, "failed", "Cannot record turn. No tools ran.", "unsaved")
        actions = ()
        answer = ""
        try:
            loop = self._run_turn(query, progress, partial(tool_executor.execute_tool_calls, turn_id=tid), tid)
            answer = loop.final_text
            actions = tuple((r["name"], r["status"]) for r in executions.get_tool_executions(tid))
            failures = [name for name, status in actions if status != "succeeded"]
            status = "partial" if failures else loop.status
            if failures:
                answer = "Unconfirmed actions: " + ", ".join(failures) + "\n" + answer
            if status == "failed":
                turns.update_turn_status(tid, "partial" if actions else "failed")
                return TurnResult(tid, self.session_id, "partial" if actions else "failed",
                                  answer + (f" Use /resume {tid}." if actions else ""), "journal", actions)
            history = self.context.messages + [{"role": "user", "content": query}] + loop.history_messages
            history[-1] = {"role": "assistant", "content": answer}
            pending = self.pending_chunk + [(query, answer)]
            with local_db.atomic_transaction():
                if not active_sessions_db_client.record_completed_turn(self.session_id, (query, answer, tid)):
                    raise RuntimeError("Could not persist turn")
                if status == "completed":
                    extraction_worker.queue_turn(self.session_id, query, answer)
                count = active_sessions_db_client.get_turn_count(self.session_id)
                if not count:
                    raise RuntimeError("Missing turn count")
                if count % CHUNK_INTERVAL_TURNS == 0:
                    chunk_summary_worker.queue_chunk(self.session_id, pending, reflect=True,
                        goal=self.context.pad.get_current_goal(), last_error=self.context.pad.get_last_error(),
                        turn_count=count)
                    pending = []
                if not active_sessions_db_client.save_full_conversation(self.session_id, history):
                    raise RuntimeError("Snapshot failed")
                turns.update_turn_status(tid, status)
            self.context.messages = history
            self.pending_chunk = pending
            return TurnResult(tid, self.session_id, status, answer, "saved", actions)
        except (Exception, KeyboardInterrupt) as exc:
            log.exception("Interrupted turn %s", tid)
            status = "partial" if answer else "failed"
            try:
                actions = tuple((r["name"], r["status"]) for r in executions.get_tool_executions(tid))
                if actions:
                    status = "partial"
                turns.update_turn_status(tid, status)
            except Exception:
                log.exception("Journal unavailable")
            if isinstance(exc, KeyboardInterrupt):
                raise
            warning = "Response was not saved." if answer else "Could not complete this response."
            if actions:
                warning += f" Use /resume {tid} to check recorded actions."
            return TurnResult(tid, self.session_id, status, (answer + "\n" + warning).strip(),
                              "unsaved", actions, (warning,))

    def resume(self, turn_id=None):
        with self.context.turn_lock, self.context.bind():
            return agent_turn_recovery.resume_turn(turn_id, self.complete, self.context, self.session_id)

    def _run_turn(self, query, progress_callback, execute_tools, turn_id):
        if not self.context.messages:
            self.context.messages.append({"role": "system", "content": prompt_builder.SYSTEM_PROMPT})

        # CHANGED: Keep the query separate from retrieved memory in history.
        # The request budgeter attaches the memory that fits each iteration.
        self.context.pad.begin_task(query)
        dynamic_context = prompt_builder.build_dynamic_context(query)
        user_message = {"role": "user", "content": query}

        # The task loop owns the iteration policy. This callback records progress
        # in scratchpad/logs and forwards safe status events to the CLI.

        def _record_progress(event):
            try:
                self.context.pad.record_agent_progress(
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
            if progress_callback and event.status not in {"complete", "partial", "failed"}:
                progress_callback(event)

        request_messages = history_manager.get_trimmed_history(self.context.messages) + [user_message]

        def complete(messages, **kwargs):
            return self.complete(messages, memory_context=dynamic_context,
                                 current_index=len(request_messages) - 1, **kwargs)

        loop_result = run_agent_loop(
            initial_messages=request_messages, complete=complete,
            execute_tools=execute_tools,
            on_progress=_record_progress, max_iterations=MAX_TOOL_ITERATIONS_PER_TASK,
        )
        return loop_result

    def flush_pending_chunk(self, timeout: float = 120.0) -> bool:
        """Summarize remaining partial turns and wait for chunk persistence."""
        if self.pending_chunk:
            chunk_summary_worker.queue_chunk(
                self.session_id, list(self.pending_chunk),
                turn_count=active_sessions_db_client.get_turn_count(self.session_id),
            )
            self.pending_chunk.clear()
        return chunk_summary_worker.flush_and_wait(timeout=timeout)
