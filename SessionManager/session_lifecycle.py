"""Coordinate session startup and shutdown.

Recovery of interrupted sessions and reflection consolidation have their
own modules so each can handle its failures independently of session closure.
"""

from datetime import datetime, timezone

# Session recovery and reflection review have independent failure handling.
from SessionManager import session_finalization
from SessionManager.session_recovery import recover_stale_sessions, render_conversation_snippet
from SessionManager.reflection_consolidation import consolidate_reflections

from MemoryManagement.shortterm_memory.scratchpad import active_pad
from MemoryManagement.semantic_memory.semantic_memory_store import semantic_memory
import SessionManager.session_memory_tracker as session_memory_tracker
import Database.sessions.active_sessions_db_client as active_sessions_db_client
import Database.knowledge_graph.kg_sleep_queue_db_client as kg_sleep_queue_db_client
import MemoryManagement.episodic_memory.episodic_memory_store as episodic_memory_store
import MemoryManagement.episodic_memory.episode_summarizer as episodic_summarizer
import LLMEngine.workers.reflection_worker as reflection_worker
from GlobalHelpers.logger import get_logger, set_session_id, attach_session_file_handler

log = get_logger(__name__)

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def on_session_end(session_id: str) -> None:
    """
    Called when user types /stop, the session exits cleanly, or as the
    shutdown fallback in LLMEngine/cli.py's finally block (Ctrl+C /
    uncaught exception). Writes a structured session summary into working
    memory, and writes an episodic memory row for this session — then
    wipes the scratchpad.

    Idempotent: LLMEngine/cli.py's clean /stop path and its finally-block
    fallback can both end up calling this for the same session_id (by
    design — the finally block is a safety net, not an alternative
    path). The active_sessions marker is what makes that safe: once a
    session has been closed once, is_session_active() returns False and
    every subsequent call is a fast no-op.
    """
    from Database.jobs import durable_jobs_db_client
    # CHANGED: A timed-out chunk still needs its session row on replay.
    if durable_jobs_db_client.blocking_session_jobs(session_id):
        log.warning("Keeping session %s for unfinished memory jobs.", session_id)
        return
    if not active_sessions_db_client.is_session_active(session_id):
        log.info("on_session_end(%s): session already closed — skipping duplicate call.", session_id)
        return

    # Task state belongs in the session narrative. Only reviewed reflections,
    # explicit saves and semantic extraction can promote a lasting fact.
    goal = active_pad.get().get_current_goal()
    completed_subtasks = active_pad.get().get_completed_subtasks()
    last_error = active_pad.get().get_last_error()

    try:
        import Tools.working_memory_tool as working_memory_tool

        summary_parts = []
        if goal:
            summary_parts.append(f"Goal: {goal}")
        if completed_subtasks:
            summary_parts.append(
                "Completed: " + "; ".join(str(t) for t in completed_subtasks[:5])
            )
        if last_error:
            summary_parts.append(f"Last error: {str(last_error)[:200]}")

        if summary_parts:
            result = working_memory_tool.insert_working_memory(
                memory_type="session_summary",
                key="session_summary",
                value=" | ".join(summary_parts),
                priority=0.6,
                relevance=0.6,
                source="session_end",
            )
            if result is None:
                log.warning("Session-end working memory summary failed to insert.")
    except Exception:
        log.exception("Failed to write session-end working memory summary (non-fatal).")

    # 6. Write the episodic memory row for this session.
    #
    # CHANGED: now stored via episodic_memory_store (Chroma) instead of
    # the old SQLite table, and the summary itself is built from the
    # rolling chunk_summaries that accumulated live during the session
    # (LLMEngine/workers/chunk_summary_worker.py) rather than trying to
    # re-summarize the raw transcript in one call at the end — by
    # session end that transcript may be too long to fit in a single
    # call, which is the whole reason chunking happens live in the
    # first place.
    try:
        from SessionManager.conversation_reconstructor import recovered_narrative
        snapshot = active_sessions_db_client.recovery_snapshot(session_id)
        turn_count = snapshot["turn_count"]
        started_at = active_sessions_db_client.get_started_at(session_id) or _now()
        ended_at = _now()
        related_semantic_ids = snapshot["related_semantic_memory_ids"]
        chunk_summaries = recovered_narrative(snapshot)
        if turn_count >= 2:
            reflection_context = chunk_summaries or [
                render_conversation_snippet(
                    active_sessions_db_client.get_full_conversation(session_id), max_chars=4000
                )
            ]
            reflection_worker.queue_reflection_job(
                session_id, reflection_context, goal=goal, last_error=last_error,
                turn_count=turn_count, trigger="session_end", job_id="reflection-end-" + session_id,
            )
            if not reflection_worker.flush_and_wait(timeout=60):
                log.warning("Reflection drain timed out for session %s.", session_id)

        # BUG FIX: summarize_session()'s fallback path always appended
        # "Turn count: N" unconditionally, so its "no notable activity"
        # branch could never actually trigger — every trivial session
        # (immediate /stop or Ctrl+C, turn_count=0) was still writing a
        # real, searchable episode like "Summary: Turn count: 0" into
        # episodic memory, polluting search/recent-episode results with
        # noise. Skip the write entirely below a minimal activity bar.
        if turn_count == 0 and not chunk_summaries:
            log.info(
                "Session %s had negligible activity (turn_count=%d, no goal, no completed subtasks) — "
                "skipping episodic memory write.",
                session_id, turn_count,
            )
            active_sessions_db_client.close_session(session_id)
        else:
            summary_result = episodic_summarizer.summarize_session(
                goal=goal,
                completed_subtasks=completed_subtasks,
                memory_updates=active_pad.get().get_memory_updates(),
                last_error=last_error,
                turn_count=turn_count,
                chunk_summaries=chunk_summaries,
            )

            conversation_text = "\n\n".join(chunk_summaries) or render_conversation_snippet(
                active_sessions_db_client.get_full_conversation(session_id))
            if not session_finalization.finalize_session(conversation_text,
                session_id=session_id,
                title=summary_result["title"],
                summary=summary_result["summary"],
                key_topics=summary_result.get("key_topics", []),
                start_time_iso=started_at,
                end_time_iso=ended_at,
                turn_count=turn_count,
                outcome=None,  # left unset until a real completion signal exists
                related_semantic_memory_ids=related_semantic_ids,
                importance=0.5,
            ):
                return
    except Exception:
        log.exception("Retaining session %s for finalization retry.", session_id)
        return

    # 7. Session-end reflection consolidation: review all reflection rows
    #    written during this session, hard-delete noise, promote high-value
    #    directives to semantic memory. Runs AFTER the episodic write so
    #    the episode already exists if we need to reference the session arc.
    #    Fully non-fatal — wrapped internally with its own try/except.
    try:
        consolidate_reflections(session_id)
    except Exception:
        log.exception(
            "on_session_end: consolidate_reflections raised unexpectedly for session %s (non-fatal).",
            session_id,
        )

    active_pad.get().reset()
    log.info("Session %s ended — scratchpad promoted and cleared.", session_id)


def _format_recent_episodes(episodes: list) -> str:
    """Renders the passive 2-episode prefetch into a compact digest for
    the scratchpad. Deliberately short — this is the always-on context
    floor, not a full recall; that's what search_episodic_memory and the
    deterministic trigger are for (see Chunk D)."""
    if not episodes:
        return ""
    lines = ["RECENT SESSIONS:"]
    for ep in episodes:
        title = ep.get("title") or "(untitled)"
        summary = ep.get("summary") or ""
        lines.append(f"  - {title}: {summary}")
    return "\n".join(lines)


def on_session_start(session_id: str, user_query: str = ""):
    """
    Called at the beginning of every session.
    Sweeps for any previous session that crashed without a clean
    shutdown and recovers it, registers THIS session as in-progress, and
    seeds the scratchpad with relevant semantic context AND a passive
    digest of the last 2 episodes so the LLM doesn't start cold.
    """
    # Set the active session id for log lines and create a per-session file
    set_session_id(session_id)
    try:
        handler = attach_session_file_handler(session_id)
    except Exception:
        handler = None
        log.exception("Failed to attach session file handler for %s", session_id)

    # Crash recovery: must run BEFORE this session registers itself,
    # otherwise get_stale_sessions' exclusion filter is irrelevant but
    # ordering still matters for clarity/logging (recover old sessions,
    # then announce the new one).
    try:
        recover_stale_sessions(current_session_id=session_id)
    except Exception:
        log.exception("Crash-recovery sweep failed at session start (non-fatal).")

    try:
        active_sessions_db_client.start_session(session_id)
    except Exception:
        log.exception("Failed to register active_sessions marker for session %s (non-fatal).", session_id)

    # Pull goals and recent experience to seed context (semantic memory)
    goals = semantic_memory.retrieve_as_text(
        query="what is the user working on", k=2, category="goals"
    )
    experience = semantic_memory.retrieve_as_text(
        query="recent user activity", k=2, category="experience"
    )

    # Passive episodic seed: last 2 episodes, unconditionally — this is
    # the "prefetching summary of previous 2 sessions" floor. Kept small
    # deliberately to keep the always-on token cost low; anything beyond
    # this relies on search_episodic_memory or the deterministic trigger
    # (Chunk D), not this passive seed.
    recent_episodes_digest = ""
    try:
        recent_episodes = episodic_memory_store.get_recent_episodes_capped()
        recent_episodes_digest = _format_recent_episodes(recent_episodes)
    except Exception:
        log.exception("Failed to fetch recent episodes for session start seed (non-fatal).")

    context = "\n".join(filter(None, [goals, experience, recent_episodes_digest]))

    if context:
        # Store as a retrieved memory so it appears in the scratchpad
        active_pad.get().add_retrieved_context(context)
    log.info("Session %s started with semantic context.", session_id)
    return handler
