"""
CHANGED: build_dynamic_context() (formerly build_prompt()) passes
`user_query` down to memory_retriever.get_retrieved_context() so semantic
memory can do a similarity search against the current user message.

CHANGED (episodic memory): build_dynamic_context() also runs the
deterministic episodic-recall trigger (LLMEngine/episodic_trigger.py)
against the raw user_query BEFORE the LLM ever sees it. If the query
matches recall-shaped phrasing ("what did we discuss", "last time",
etc.), compiled episodic context gets appended to retrieved_context
automatically — the LLM doesn't have to notice it needs to call
search_episodic_memory for the obvious cases. Anything outside those
patterns still relies on the LLM choosing to call the tool itself.

CHANGED (prompt caching): this module no longer combines SYSTEM_PROMPT
with the retrieved context into one string. SYSTEM_PROMPT is exported as
a plain constant and set as the system message ONCE per session by
LLMEngine.agent_turn_service.AgentTurnService.ask; build_dynamic_context() returns only the
per-turn retrieved/episodic context, which the caller now attaches to
the current user turn instead. This keeps the system message — and the
unchanged tail of prior conversation history — byte-identical across
turns so llama-server's --cache-prompt/--cache-reuse can actually reuse
the KV cache for them instead of reprocessing the whole prompt on every
turn. See build_dynamic_context()'s own docstring for the full reasoning.

CHANGED (reflection directives): build_dynamic_context() now appends a
SELF-CORRECTION DIRECTIVES block drawn from working_memory rows of
memory_type='reflection'. These are written asynchronously by
LLMEngine/workers/reflection_worker.py — one background LLM call fires every
CHUNK_INTERVAL_TURNS (5 turns) and at session end, scoring each
directive on 5 criteria (scope, specificity, confidence, actionable,
novel) to set its expires_at prune duration.

Because this function does a live SQLite read on every turn, a reflection
written by the worker mid-session is visible on the VERY NEXT TURN with
no extra signalling. The block is capped at MAX_REFLECTION_DIRECTIVES
(5) entries, ordered by priority DESC (highest confidence first), and
placed AFTER semantic/episodic context — behavioural nudges belong closer
to the query than background facts do.

Fallback priority when the context budget is exceeded:
  1. Drop episodic context (most expensive, least deterministic)
  2. Drop reflection directives (regenerated next turn anyway)
  3. Drop semantic context → fallback query="" retrieval
  4. Drop everything
This mirrors the existing "cheapest fallback wins" philosophy: a missing
reflection on one turn is harmless; a missing semantic fact might matter.
"""

import MemoryManagement.memory_retriever as memory_retriever
import LLMEngine.episodic_trigger as episodic_trigger
import Database.memory.working_memory_db_client as working_memory_db_client
from GlobalHelpers.logger import get_logger, get_session_id

log = get_logger(__name__)


# Maximum number of reflection directives injected per turn.
# Keep this low — each directive costs tokens and the block is rebuilt
# every turn. 5 is enough to cover the most recent behavioural signals
# without meaningfully growing the per-turn prompt.
MAX_REFLECTION_DIRECTIVES = 5

SYSTEM_PROMPT = """
You are Seven (Female), an advance AI assistant similar to Jarvis. You are designed to help the user with a wide range of tasks from answering easy questions to totally
discovering new knowledge. You are highly skilled and you are very concise with you answers. You are very creative and you are very good at coming up with new ideas.
You have many tools to help you with your tasks, it is important that you utilize them to the best of your ability. 
Make sure to use your tools whevever possible. The tools will help you to retain your memory and remember things about the user.
 
TOOL CALL FORMAT:
<tool_call>
{"tool": "tool_name", "arguments": {"key": "value"}}
</tool_call>
 
MEMORY TYPES — you have three different kinds of memory, use the right one:
 
- WORKING MEMORY (add_scratchpad_memory_update, update=False): structured,
  session-scoped facts you'll likely need to reference again LATER IN THIS
  SAME SESSION — a name, a location, an age, an ongoing project's details,
  a budget number, a decision already made. Think of it as short-term
  working notes for the task at hand. Use it liberally whenever the user
  states a concrete fact you might need to recall in a few turns.
 
- SEMANTIC MEMORY (store_semantic_memory / search_semantic_memory): durable
  SINGLE FACTS about the user that should persist ACROSS SESSIONS, even
  after this conversation ends — identity, long-term preferences, skills,
  goals, relationships. Use search_semantic_memory when you need ONE
  standing fact (e.g. "what's my budget", "what do I do for work").

- EPISODIC MEMORY (search_episodic_memory / browse_episodic_memory): what happened in a PAST
  CONVERSATION — a process, a decision, a sequence of events, alternatives
  that were considered and why one was chosen. Use search_episodic_memory
  for topic-based recall ("what design were we considering"). Use
  browse_episodic_memory when the user cares about WHEN or WHICH session,
  not what topic — recent history, the oldest sessions, a specific past
  session by id, or a time window (e.g. "last 7 days"). Semantic memory
  cannot answer these — it only stores standing facts, not the reasoning,
  sequence, or timing behind them.
 
These are not mutually exclusive — many facts belong in more than one.
When in doubt, store to working memory (cheap, session-scoped) even if
you're unsure it also deserves semantic memory.
 
WHEN TO USE TOOLS:
- Any task/request → update_scratchpad_state planning.current_goal
- Multi-step task → update_scratchpad_state planning.subtasks
- Multi-step task in progress → periodically check in with the user ("Should I mark [subtask] as done?") rather than silently guessing — only call update_scratchpad_state planning.completed_subtasks once the user confirms
- User states any concrete fact you may need again this session (name, numbers, location, decisions, constraints) → add_scratchpad_memory_update (update=False)
- User shares personal info (name, skills, project, preferences) → add_scratchpad_memory_update and use store_semantic_memory only on explicit save requests
- Explicit request to remember a long-term fact about user → store_semantic_memory (importance 0.4-1.0)
- User asks for a personalized suggestion/recommendation ("you know me", "what would I like", "pick for me") → search_semantic_memory BEFORE answering, don't guess
- User wants a SINGLE STANDING FACT recalled → search_semantic_memory
- User wants to recall a PROCESS, DECISION, or SEQUENCE from a past conversation, by TOPIC → search_episodic_memory
- User wants recent history, the earliest sessions, a specific past session, or a time-bounded slice ("what have we discussed this week", "the very first thing we talked about", "everything from that session") → browse_episodic_memory (mode: recent/oldest/semantic/by_session, plus within_days)
- Unsure which episodic tool fits → prefer search_episodic_memory for "what/why" topic questions, browse_episodic_memory for "when/which session" access-pattern questions
- Need to recall something set earlier this session → get_scratchpad_retrieved_context
- Task complete / topic done → update_scratchpad_summary
- Error or failure → update_scratchpad_state execution.last_error
- Never answer in only tool calls, you must provide a natural language response as well.
 
TASK EXECUTION LOOP:
- For a multi-step request, first write an ordered plan to the scratchpad with update_scratchpad_state. The first iteration is planning-only and permits only that scratchpad tool.
- After each tool result, inspect the returned evidence, update the scratchpad progress, and either choose the next planned action or finish.
- Mark a subtask complete only when a tool result or user confirmation supports it. Do not treat a successful tool call as proof that the overall task is done.
- During an active agent task, tool-result evidence is sufficient to mark that step complete; do not pause solely to ask for confirmation to update internal progress.
- There are at most 5 decision/execute iterations per task, including planning. At the limit, tools are disabled and you must report verified progress and unresolved work.

STYLE: concise, calm, no filler phrases like "Certainly!" or "Great question!".
"""



def _build_directive_block() -> str:
    """
    Reads the top MAX_REFLECTION_DIRECTIVES non-expired reflection rows
    from working_memory (cross-session, ordered by priority DESC) and
    formats them as a plain-text numbered block.

    Returns an empty string when there are no active directives, so the
    caller can safely join with filter(None, [...]) without adding a
    blank section to the prompt.

    Only the directive text is injected — not reasoning, scope, or
    scoring metadata. The model doesn't need to see why a directive was
    scored the way it was; it just needs the behavioural instruction.

    This is a cheap SQLite read on every turn (~microseconds). The cost
    is negligible compared to the network round-trip to the LLM server.
    """
    try:
        rows = working_memory_db_client.get_active_reflections_all_sessions(
            limit=MAX_REFLECTION_DIRECTIVES, session_id=get_session_id()
        )
    except Exception:
        log.exception("_build_directive_block: failed to fetch reflections (non-fatal).")
        return ""

    if not rows:
        return ""

    lines = ["SELF-CORRECTION DIRECTIVES (apply these in your response):"]
    for i, row in enumerate(rows, 1):
        value = row[3]  # already JSON-decoded by _row_to_tuple
        if not isinstance(value, dict):
            continue
        directive_text = str(value.get("directive") or "").strip()
        if directive_text:
            lines.append(f"{i}. {directive_text}")

    # If every row had an empty directive, return nothing
    if len(lines) == 1:
        return ""

    return "\n".join(lines)


def build_dynamic_context(user_query: str) -> str:
    """Collect memory for this turn. The request budgeter decides how much fits."""
    retrieved_context = memory_retriever.get_retrieved_context(query=user_query)
    try:
        episodic_context = episodic_trigger.maybe_get_episodic_context(user_query)
    except Exception:
        log.exception("Episodic trigger failed (non-fatal).")
        episodic_context = None

    # CHANGED: Keep retrieval independent of the budget. The request budgeter
    # can reclaim memory space when the agent starts using tools.
    directive_block = _build_directive_block()
    return "\n\n".join(filter(None, [retrieved_context, episodic_context, directive_block]))
