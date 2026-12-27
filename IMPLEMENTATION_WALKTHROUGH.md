# Repository Implementation Walkthrough

This guide maps the review fixes and bounded agent-loop work in this repository to the files, functions, and code sections that implement them. It is intended as a reading guide: start with the execution flow, then follow the file map into each component.

## Scope and how to read this guide

There are two code-change layers covered here:

1. **Earlier committed review fixes** in commit `0b2d4e4` (`Fix tool history, memory workflows, and session handling`). These include tool-history/schema/executor fixes, background configuration defaults, knowledge-graph queue status, and chunk-worker draining.
2. **Current uncommitted agent-loop implementation** in `LLMEngine/agent_loop.py` and the corresponding changes in the client, CLI, scratchpad, prompt, and tool executor.

Line references below refer to the current checkout. They are meant to get you to the relevant block; read surrounding code as well because the behavior often crosses file boundaries. Unchanged legacy behavior is described only where needed to explain how the new work fits together.

## One task, from input to response

```text
CLI input
  -> ask_llm(query)
     -> add stable system prompt and current-turn memory context
     -> reset per-task scratchpad plan/progress
     -> run_agent_loop (maximum 5 decision/execute iterations)
        1. planning decision: only update_scratchpad_state is exposed
        2. execute returned tool call(s), capture results
        3. give results and next-step instruction to the model
        4. repeat until a text-only answer or the iteration cap
     -> append completed protocol history to conversation history
     -> enqueue memory extraction, update heartbeat/chunk summary/backup
  -> CLI prints progress and final response
```

The five-iteration limit counts the planning iteration. Thus, if planning itself emits a tool call, at most four later tool-call batches are available. At the cap, the loop makes one **tools-disabled final synthesis request**; that request cannot execute another tool.

## Current uncommitted agent-loop work

### `LLMEngine/agent_loop.py`

This is the new orchestration module. It accepts model-completion and tool-execution callbacks instead of depending directly on the live model or database. This keeps the loop independently testable and leaves HTTP, tool registry, persistence, and UI responsibilities in their existing modules.

| Lines | Code | Purpose |
|---|---|---|
| 1–7 | Module docstring | States ownership boundaries and the five tool-batch cap; documents the tools-disabled final synthesis. |
| 10–11 | Parser imports | Uses the existing tag-call parser and strips tool-call markup from final text. |
| 16–17 | Constants | Defines the cap (`5`) and the one tool allowed during planning (`update_scratchpad_state`). |
| 20–27 | `AgentProgress` | Immutable event sent to the CLI/scratchpad/log callback: iteration, status, action, tool names, and result snippets. It contains status, not private reasoning. |
| 30–35 | `AgentLoopResult` | Carries final response, messages that should be persisted, tool-iteration count, cap flag, and tools used. |
| 38–60 | `run_agent_loop` signature and setup | Injects completion/execution functions; rejects invalid zero/negative limits; separates working context from messages to persist; defines exception-isolated progress notifications. |
| 62–70 | Initial event and loop start | Emits planning status and iterates from 1 through the configured maximum. Iteration 1 is marked as planning-only. |
| 71–82 | Model decision and tool parsing | Restricts the first completion’s schemas to the scratchpad tool; reads native calls and parses tag-based calls from model text. |
| 84–98 | Natural-language completion path | If the model requests no tools, strips call markup, applies an empty-response fallback, stores the final assistant message, emits `complete`, and returns. |
| 100–119 | Tool execution and result classification | Records the iteration and tool names, emits `executing`, calls the executor with the planning allowlist when appropriate, then separates native-ID results from `tag-N` results. |
| 121–143 | Protocol-correct history | Stores a native assistant tool-call message and one matching `role: tool` response per native call ID. For tag calls, stores the assistant message and adds results as user context because tag calls have no native IDs. |
| 145–156 | Next-decision instruction | Adds an ephemeral instruction to the *working* request context to compare evidence against the plan and continue or answer. It is not added to `history_messages`, so the loop-control text does not become part of the persisted transcript. |
| 158–165 | Result summaries and review event | Creates bounded snippets for progress reporting and emits the `reviewing` status before the next decision. |
| 167–197 | Iteration-cap finalization | On the last iteration, calls the model with tools disabled, asks for verified and unresolved work, falls back to a conservative message on failure/empty text, stores that final response, emits the cap status, and returns with the cap flag set. |
| 199–200 | Defensive unreachable branch | Raises if future edits accidentally allow the loop to fall through without returning. |

### `LLMEngine/llm_client.py`

The client remains responsible for preparing the request, calling the model, saving conversation state, and starting downstream memory/session work. It delegates the iterative decision policy to `agent_loop.py`.

| Lines | Code | Purpose |
|---|---|---|
| 47–48 | New imports | Imports the singleton scratchpad and the loop entry point/cap. |
| 106–111 | `request_completion` parameters | Adds `allowed_tool_names` so callers can limit the tool schemas offered for a particular model decision. |
| 134–149 | Tool schema payload construction | Starts from registered tools and filters them by the allowlist when supplied; normal iterations keep all registered tools. |
| 183 | `ask_llm(query, progress_callback=None)` | Adds an optional progress sink while preserving existing callers that only pass a query. |
| 203–208 | Task initialization | Builds the user message as before, then calls `scratchpad.begin_task(query)` to reset per-task planning/execution state. |
| 210–226 | `_record_progress` nested callback | Records events in scratchpad, logs status/action/tools/result snippets, and forwards the event to the optional CLI callback. Scratchpad/log failures are caught so reporting does not stop task execution. |
| 228–233 | Loop invocation | Builds the request from trimmed history plus the new user message and passes the model/executor callbacks to the loop with the configured cap. |
| 234–240 | History commit and extraction activity | Appends the user turn and the loop’s completed protocol messages only after the loop produced a final response; creates the assistant activity summary with the tools used and queues memory extraction. |
| 245 onward | Existing heartbeat/chunk/backup/return work | Continues the established post-turn behavior: update active-session heartbeat, queue chunk summaries at the configured interval, save the full conversation snapshot, and return formatted text. These remain in the client rather than the loop. |

This commit-after-response ordering prevents failed model requests from leaving a dangling user message in persistent in-memory chat history. Intermediate tool messages are still included when the task completes, so future model turns can see the protocol history.

### `ToolCalling/executor.py`

The executor remains the boundary that validates/normalizes tool calls and invokes registered functions.

| Lines | Code | Purpose |
|---|---|---|
| 1–14 | Module documentation | Describes native calls and tag calls, and that both kinds return result strings for the loop. |
| 25–30 | `execute_tool_calls` signature | Adds an optional allowlist while retaining the existing text/native-call inputs. |
| 33–50 | Native-call normalization | Parses native JSON arguments, marks invalid JSON without executing it, and normalizes function name, arguments, and call ID. |
| 52–58 | Tag-call execution | Runs permitted tag calls; returns an explicit unavailable result for a call blocked by the planning allowlist. |
| 59–66 | Native-call execution | Applies the same allowlist behavior to native calls and returns each result under its actual call ID. |
| 70–105 | `_run_call` | Validates tool name, registry membership, JSON argument validity, and object-shaped arguments; passes only declared arguments to the tool; catches tool exceptions and returns an error string. It does not retry a `TypeError` with empty arguments. It serializes dict/list results and truncates tool output. |

### `MemoryManagement/shortterm_memory/scratchpad.py`

The scratchpad stores transient state for the active user task in addition to its existing session summary and memory-update state.

| Lines | Code | Purpose |
|---|---|---|
| 42–47 | Added execution fields | Adds `agent_iteration` and `task_status` to the scratchpad execution state. |
| 52–53 | Lifecycle comment | Explains that task plan/progress is separate from session summary and memory-update history. |
| 57–72 | `begin_task(goal)` | Sets the current goal, clears old subtasks/completions/tool outputs, resets execution fields, and initializes the task in planning status. Session-level summary/memory-update data is not cleared here. |
| 74–104 | `record_agent_progress(...)` | Updates current status, iteration, active tool, current/next action, result snippets, and an event history. Keeps the most recent 16 events so later progress updates do not erase earlier evidence. |

The loop’s result snippets are capped at 500 characters per event in this state; the live model tool result itself is separately capped by the executor and passed back into the model context.

### `PromptBuilder/prompt_builder.py`

| Lines | Code | Purpose |
|---|---|---|
| 120–121 | Existing tool guidance context | The new instructions are placed beside the existing tool-use guidance in the system prompt. |
| 123–128 | `TASK EXECUTION LOOP` prompt section | Tells the model to write a plan first, inspect results, use evidence before marking progress complete, observe the five-iteration cap, and report unresolved work at the cap. The code-level allowlist and cap enforce the two constraints that should not rely on prompt compliance alone. |

### `LLMEngine/cli.py`

| Lines | Code | Purpose |
|---|---|---|
| 23 | Cap import | Lets the CLI display the same configured maximum used by the loop. |
| 31–45 | `_show_agent_progress(event)` | Prints concise planning, executing, reviewing, complete, and cap-reached status. It prints tool names and status only, not model reasoning. |
| 145 | Normal-turn call | Supplies the progress callback to `ask_llm`; all existing CLI commands and final answer printing remain in place. |

### `tests/test_agent_loop.py`

| Lines | Test | What it verifies |
|---|---|---|
| 6–11 | `_call` helper | Constructs a native tool-call payload for deterministic loop tests. |
| 14–47 | `test_loop_plans_before_tools_then_inspects_results` | Checks planning-only allowlist, that the planning tool result is included on the next decision, that a later tool can run, and that native history has assistant/tool pairs followed by the final assistant message. |
| 50–75 | `test_loop_never_exceeds_five_iterations_and_final_call_has_no_tools` | Checks the hard maximum, cap result flag, and tools-disabled final synthesis request. |
| 78–108 | `test_scratchpad_records_task_iteration_and_verified_result_summaries` | Checks task initialization, state updates, and retention of earlier evidence in the event trace. |

## Earlier committed review fixes (`0b2d4e4`)

These are already part of `HEAD`, not part of the current uncommitted loop diff. They address issues found during the earlier implementation review.

### LLM history and tool behavior

| File / lines | Function or block | Change and reason |
|---|---|---|
| `LLMEngine/history_manager.py:41–62` | `get_trimmed_history()` | Trims by user-turn boundaries rather than a fixed count of messages. A tool call and its result remain attached to their originating turn, avoiding a history that starts with an unmatched tool result. |
| `LLMEngine/llm_client.py:183–301` | `ask_llm()` | The earlier implementation was changed to commit user history after a completion succeeds, feed actual native tool results into follow-up context, preserve native tool-call/result message structure, and include tag-call results in a follow-up. The current agent-loop version replaces the one-round follow-up logic while retaining the result/history guarantees. |
| `ToolCalling/tool_schema.py:8–105` | `_annotation_schema()` and `build_tool_schema()` | Builds JSON Schema types from Python annotations (including arrays/objects and optional/union types), falls back to declared description prefixes, and marks only parameters without Python defaults as required. This avoids forcing optional values and avoids representing every value as a string. |
| `ToolCalling/executor.py:25–105` | `execute_tool_calls()` and `_run_call()` | Malformed JSON arguments are rejected; only declared arguments are passed; tool exceptions become result strings; a `TypeError` no longer triggers a dangerous retry with no arguments. |
| `LLMEngine/llm_client.py:152–178` | Response parsing in `request_completion()` | Uses the shared request lock, supplies missing native call IDs, and discards native tool calls when the response is explicitly truncated at the token limit. |

### Worker and session reliability

| File / lines | Function or block | Change and reason |
|---|---|---|
| `LLMEngine/workers/chunk_summary_worker.py:44–100` | `queue_chunk()`, `_chunk_worker()`, `flush_and_wait()` | Tracks queued/in-flight chunks with a condition and count; shutdown can wait until summaries are persisted or a timeout expires. |
| `LLMEngine/cli.py:107–175` | `run()` | Keeps orderly shutdown behavior, including flushing background work and ending the session in the finalizer. The agent-loop addition only wires progress into the normal turn. |
| `GlobalHelpers/config.py:58–106` | Required settings and `_load_settings()` | Background-model-specific environment settings are optional; the background model can fall back to the main model setting. This allows startup without separately configured background model values. |

### Knowledge-graph support and timeout note

| File / lines | Function or block | Change and reason |
|---|---|---|
| `KnowledgeGraph/memory_selector.py:287–302` | `get_queue_status()` | Returns the actual total and pending counts rather than reporting pending count as both values. |
| `KnowledgeGraph/operation_proposer.py:221–324` | `propose_operations()` timeout branch | The timeout path now returns `None`, preventing later code from referring to an unset response. **Review note:** the current implementation still increments a module-level `retries` counter (`operation_proposer.py:78–79, 245, 317–322`). That counter persists across calls; it is not a local per-call retry count. This is a remaining difference from the originally requested local-counter behavior and should be reviewed separately. |

The earlier review test `tests/test_review_fixes.py` covers optional background settings, tool schema optionality/types, history turn trimming, executor no-retry/malformed-JSON behavior, operation-proposal timeout return, accurate queue counts, and chunk-worker draining.

## Key data shapes and protocol details

### Native tool call

The model’s assistant message contains `tool_calls`. Each call has an ID. The loop appends one `role: tool` message with the matching `tool_call_id` and actual result. This is why the next model request can inspect tool output and why the stored transcript remains structurally valid.

### Tag-based tool call

Tag calls use `<tool_call>...</tool_call>` text and have no native call IDs. The loop therefore places their results into a user-context message labeled `Tool results:` instead of fabricating `role: tool` messages with invented IDs.

### Progress event

`AgentProgress` is an observational event. The loop catches callback exceptions so console output or progress logging cannot prevent task execution. Progress currently travels to three places: scratchpad state, Python logs, and CLI output.

## SOLID-oriented separation

- **Single responsibility:** `agent_loop.py` coordinates decisions and iterations; `llm_client.py` owns model HTTP and turn persistence; `executor.py` validates/invokes tools; scratchpad owns transient task state; CLI owns presentation.
- **Open for extension:** the loop accepts callbacks and can be tested with fake completions/tools without starting the model or database.
- **Dependency inversion:** orchestration depends on callable interfaces supplied by the client, not concrete model/server implementations.
- **Interface compatibility:** `ask_llm(query)` still works; the progress callback is optional. Tool execution’s new allowlist is optional for existing callers.

## Verification performed

- `python -m pytest -q tests/test_agent_loop.py tests/test_review_fixes.py` — 12 passed.
- `python -m py_compile` on the changed Python modules — passed.
- `git diff --check` — passed; Git printed line-ending conversion warnings for several existing-style files, not whitespace errors.

These checks do not exercise a live model server or database. The tests validate orchestration and selected regressions through injected/fake functions.

## Suggested reading order

1. Read `LLMEngine/agent_loop.py` from top to bottom to understand the loop.
2. Follow its callbacks to `LLMEngine/llm_client.py` and `ToolCalling/executor.py`.
3. Read `MemoryManagement/shortterm_memory/scratchpad.py` and `PromptBuilder/prompt_builder.py` to see where the plan and progress live and what the model is instructed to do.
4. Read `LLMEngine/cli.py` to see what a user sees while a task is running.
5. Read `tests/test_agent_loop.py` and `tests/test_review_fixes.py` to see the intended behaviors captured as regressions.
6. Review the noted module-level retry counter in `KnowledgeGraph/operation_proposer.py` as follow-up work.
