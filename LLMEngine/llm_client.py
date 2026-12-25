"""
LLMEngine/llm_client.py

Core library: process bootstrap, the raw completion request, and the
ask_llm() orchestration (tool execution, follow-up handling, memory
extraction queuing, rolling episodic chunk summarization). No REPL loop
here — see LLMEngine/cli.py.

MODULARITY: this used to be one 383-line file doing five separate jobs.
Now split into:
    LLMEngine/history_manager.py       conversation history state + trimming
    ToolCalling/tool_schema.py           tool parameter dict -> JSON Schema
    LLMEngine/workers/extraction_worker.py     background memory-extraction queue
    LLMEngine/workers/chunk_summary_worker.py  background rolling episodic chunk summarizer
    LLMEngine/llm_request_lock.py      shared lock around every LLM HTTP call
    LLMEngine/cli.py                   the __main__ REPL loop
llm_client.py itself is now importable as a pure library (e.g. by tests,
or by a future non-CLI frontend) without triggering an input() loop.
"""

import os
import sys
import uuid

from ToolCalling.register import registry

if __package__ is None or __package__ == "":
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from Tools.scratchpad_tool import get_scratchpad_memory

try:
    from .response_parser import strip_tool_call_tags, format_for_display
except ImportError:
    from response_parser import strip_tool_call_tags, format_for_display

import requests
import PromptBuilder.prompt_builder as prompt_builder
from PromptBuilder.token_manager import prepare_request
import Runtime.process_manager as process_manager_module
import ToolCalling.executor as tool_executor

from Database.chroma_db import wait_for_chroma
from GlobalHelpers.logger import configure_logging, get_logger
from GlobalHelpers.config import settings

import LLMEngine.history_manager as history_manager
import MemoryManagement.shortterm_memory.scratchpad as scratchpad_state
from LLMEngine.agent_loop import run_agent_loop, MAX_TOOL_ITERATIONS_PER_TASK
import ToolCalling.tool_schema as tool_schema
import LLMEngine.workers.extraction_worker as extraction_worker
import LLMEngine.workers.chunk_summary_worker as chunk_summary_worker
import LLMEngine.workers.reflection_worker as reflection_worker
import LLMEngine.llm_request_lock as llm_request_lock
import MemoryManagement.working_memory.memory_lifecycle as working_memory_lifecycle
import MemoryManagement.episodic_memory.memory_lifecycle as episodic_memory_lifecycle
import Database.active_sessions_db_client as active_sessions_db_client

# Configure logging once for the process before other components initialize
configure_logging()
log = get_logger(__name__)

# CHANGED (background mini-LLM): previously constructed ProcessManager
# directly here for the one-and-only model. Now there are two roles —
# see Runtime/main_process.py (role="main", this is what `process_manager`
# below refers to — .session_id and .start_for_client() etc. all still
# work exactly as before) and Runtime/background_process.py
# (role="background", a small CPU-only model for memory extraction/
# summarization). bootstrap_all_models() starts main BLOCKING (same
# timing as before — the user waits on this one) and background
# NON-BLOCKING on a daemon thread (loads in parallel, doesn't delay chat
# start), then returns the main instance.
process_manager = process_manager_module.bootstrap_all_models()

try:
    # Wait for ChromaDB to finish loading in parallel with llama-server
    if not wait_for_chroma(timeout=120):
        log.warning("ChromaDB did not initialize in time.")

    from SessionManager.session_lifecycle import on_session_start
    session_id = process_manager.session_id
    # CHANGED: Start durable consumers before recovery so abandoned chunk
    # jobs can resume while their active_sessions rows still exist.
    extraction_worker.start()
    chunk_summary_worker.start()  # rolling episodic chunk summarizer, every 5 turns
    reflection_worker.start()
    chunk_summary_worker.flush_and_wait(timeout=5)
    on_session_start(session_id)
    working_memory_lifecycle.start()   # working memory TTL pruning at startup
    episodic_memory_lifecycle.start()  # episodic memory decay-by-summarization at startup
except Exception:
    log.exception("Failed to start LLM process")


# max_tokens tuned to 2048 — large enough for code-bearing tool calls,
# well within the 16384 context window, combined with the truncation
# guard in request_completion below (see review notes: 500 errors were
# previously confirmed to occur at exactly max_tokens decoded, mid
# tool-call JSON, when this was set too low).
MAX_RESPONSE_TOKENS = 2048

# Rolling episodic chunk summarization: every 5 turns, the last 5
# (query, assistant_activity) pairs get handed to
# chunk_summary_worker.queue_chunk() and this local accumulator resets.
# Deliberately a plain list, not a queue — ask_llm() is only ever called
# from the single-threaded CLI REPL loop, same as history_manager's own
# message list, so no lock is needed here.
CHUNK_INTERVAL_TURNS = 5
_current_chunk_turns: list[tuple[str, str]] = []


def request_completion(
    request_messages: list[dict],
    use_tools: bool = True,
    allowed_tool_names: set[str] | frozenset[str] | None = None,
    memory_context: str = "",
    current_index: int = 0,
) -> dict:
    """
    Returns a dict with:
        text            str   — content field from the model (may be empty)
        native_calls    list  — tool_calls list if finish_reason=tool_calls, else []
        finish_reason   str   — stop | tool_calls | length | null

    use_tools=False skips sending the "tools" schema entirely — use this
    for text-only follow-up requests (e.g. "now give your text reply")
    where forcing tool-call grammar serves no purpose and increases the
    chance of a truncated/invalid generation, especially for code-heavy
    replies.

    CHANGED: now goes through LLMEngine.llm_request_lock.post_completion
    instead of calling requests.post directly — the local server runs
    --parallel 1 and can only process one request at a time, so this
    shared lock keeps the main chat turn from racing the background
    extraction worker or the episodic chunk/session summarizers for the
    server's single processing slot.
    """
    payload = {
        "model":       settings.llm_model,
        "messages":    request_messages,
        "temperature": 0.7,
        "max_tokens":  MAX_RESPONSE_TOKENS,
    }
    if use_tools:
        available_tools = registry.list_tools()
        if allowed_tool_names is not None:
            available_tools = [tool for tool in available_tools if tool.name in allowed_tool_names]
        payload["tools"] = [
            {
                "type": "function",
                "function": {
                    "name":        tool.name,
                    "description": tool.description,
                    "parameters":  tool_schema.build_tool_schema(tool.parameters, tool.func),
                }
            }
            for tool in available_tools
        ]

    # Recalculate for every agent iteration using its actual tool schemas.
    payload["messages"] = prepare_request(
        request_messages, payload.get("tools"), memory_context, current_index,
        response_tokens=MAX_RESPONSE_TOKENS,
    )
    response = llm_request_lock.post_completion(payload, timeout=180)
    response.raise_for_status()
    data    = response.json()
    choice  = data.get("choices", [{}])[0]
    message = choice.get("message", {})
    finish_reason = choice.get("finish_reason", "")

    native_calls = message.get("tool_calls") or []
    for tool_call in native_calls:
        if isinstance(tool_call, dict) and not tool_call.get("id"):
            tool_call["id"] = f"call_{uuid.uuid4().hex}"

    # Detect truncated tool-call arguments: confirmed via llama-server
    # logs to occur at exactly max_tokens decoded, mid tool-call JSON
    # ("unexpected end of input", "missing closing quote"). If truncated,
    # the arguments are unreliable — discard rather than risk a malformed
    # downstream call.
    if finish_reason == "length" and native_calls:
        log.warning(
            "Response truncated at max_tokens mid tool-call — "
            "discarding likely-incomplete tool_calls."
        )
        native_calls = []

    return {
        "text":          message.get("content") or "",
        "native_calls":  native_calls,
        "finish_reason": finish_reason,
    }


def ask_llm(query: str, progress_callback=None) -> str | None:
    # CHANGED: the system message is now set ONCE to the literal
    # SYSTEM_PROMPT constant and never touched again for the rest of the
    # session — previously it was rebuilt every turn with per-query
    # semantic/episodic context spliced in, which meant message[0] (the
    # start of the prompt) changed almost every request and defeated
    # llama-server's --cache-prompt/--cache-reuse (see
    # PromptBuilder.prompt_builder.build_dynamic_context's docstring for
    # the full explanation). Calling this every turn with the same
    # constant string is harmless either way — identical content means
    # identical tokens, so it doesn't cost anything even though it's
    # redundant after the first call.
    history_manager.set_system_message(prompt_builder.SYSTEM_PROMPT)

    # CHANGED: Keep the query separate from retrieved memory in history.
    # The request budgeter attaches the memory that fits each iteration.
    dynamic_context = prompt_builder.build_dynamic_context(query)
    user_message = {"role": "user", "content": query}

    try:
        # The task loop owns the iteration policy. This callback records progress
        # in scratchpad/logs and forwards safe status events to the CLI.
        scratchpad_state.scratchpad.begin_task(query)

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
            return request_completion(messages, memory_context=dynamic_context,
                                      current_index=len(request_messages) - 1, **kwargs)

        loop_result = run_agent_loop(
            initial_messages=request_messages, complete=complete,
            execute_tools=tool_executor.execute_tool_calls,
            on_progress=_record_progress, max_iterations=MAX_TOOL_ITERATIONS_PER_TASK,
        )
        parsed_response = loop_result.final_text

        # Commit only after the bounded loop has a final response.
        history_manager.append_message(user_message)
        for message in loop_result.history_messages:
            history_manager.append_message(message)

        tool_summary = " ".join(f"[Called {name}]" for name in loop_result.tool_names)
        full_assistant_activity = f"{parsed_response} {tool_summary}".strip()

        extraction_worker.queue_turn(process_manager.session_id, query, full_assistant_activity)

        # Durable turn counter for episodic memory — see
        # Database/active_sessions_db_client.py. Written to SQLite (WAL
        # mode) so it survives a crash even though history_manager's
        # message list itself is only ever in-memory.
        try:
            active_sessions_db_client.heartbeat(process_manager.session_id)
        except Exception:
            log.exception("Failed to update active_sessions heartbeat (non-fatal).")

        # Rolling episodic chunk summarization: accumulate this turn,
        # and every CHUNK_INTERVAL_TURNS turns hand the accumulated
        # slice off to the background chunk summarizer, then reset for
        # the next window. Enqueuing is non-blocking — the actual LLM
        # call happens on chunk_summary_worker's own thread, guarded by
        # the same shared llm_request_lock request_completion() uses, so
        # it never competes with this turn or the extraction worker for
        # the server's single slot in an unbounded way.
        _current_chunk_turns.append((query, full_assistant_activity))
        try:
            turn_count = active_sessions_db_client.get_turn_count(process_manager.session_id)
            if turn_count > 0 and turn_count % CHUNK_INTERVAL_TURNS == 0 and _current_chunk_turns:
                chunk_summary_worker.queue_chunk(
                    process_manager.session_id, list(_current_chunk_turns),
                    reflect=True, goal=scratchpad_state.scratchpad.get_current_goal(),
                    last_error=scratchpad_state.scratchpad.get_last_error(),
                    turn_count=turn_count,
                )
                _current_chunk_turns.clear()
        except Exception:
            log.exception("Failed to queue rolling chunk summary (non-fatal).")

        # Crash backup: overwrite the full conversation snapshot every
        # turn. Cheap at the sizes this app deals with, and the
        # last-resort recovery source for whatever hasn't been
        # chunk-summarized yet (e.g. a crash within the first 5 turns,
        # before the first chunk fires) — see
        # SessionManager/session_lifecycle.py's crash-recovery path.
        try:
            active_sessions_db_client.save_full_conversation(
                process_manager.session_id, history_manager.get_full_history()
            )
        except Exception:
            log.exception("Failed to save full_conversation backup (non-fatal).")

        log.debug(get_scratchpad_memory())
        # FIX: ANSI terminal formatting is applied HERE ONLY, on the way
        # out to the caller for printing (LLMEngine/cli.py just prints
        # this return value). Everything stored above this line —
        # history_message["content"], _current_chunk_turns,
        # full_assistant_activity, and the full_conversation backup —
        # used the plain `parsed_response` and never sees ANSI codes.
        return format_for_display(parsed_response)

    except requests.exceptions.ConnectionError:
        log.error("Could not connect to local LLM server at :8081.")
        return "I couldn't connect to the local model. Please try again."
    except requests.exceptions.Timeout:
        log.error("Model timed out.")
        return "The local model timed out. Please try again."
    except requests.exceptions.RequestException as e:
        log.error("Request failed: %s", e, exc_info=True)
        return "The local model request failed. Please try again."
    except Exception:
        log.exception("Unexpected error during ask_llm")
        return "Something went wrong while generating a response. Please try again."


def flush_pending_chunk(timeout: float = 120.0) -> bool:
    """Summarize remaining partial turns and wait for chunk persistence."""
    if _current_chunk_turns:
        chunk_summary_worker.queue_chunk(
            process_manager.session_id, list(_current_chunk_turns)
        )
        _current_chunk_turns.clear()
    return chunk_summary_worker.flush_and_wait(timeout=timeout)
