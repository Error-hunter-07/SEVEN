"""Coordinate session startup and shutdown.

Recovery of interrupted sessions and reflection consolidation have their
own modules so each can handle its failures independently of session closure.
"""

from datetime import datetime, timezone

# Session recovery and reflection review have independent failure handling.
from SessionManager.session_recovery import recover_stale_sessions, render_conversation_snippet
from SessionManager.reflection_consolidation import consolidate_reflections

from MemoryManagement.shortterm_memory.scratchpad import scratchpad
from MemoryManagement.semantic_memory.semantic_memory import semantic_memory
import SessionManager.session_memory_tracker as session_memory_tracker
import Database.active_sessions_db_client as active_sessions_db_client
import Database.knowledge_graph.kg_sleep_queue_client as kg_sleep_queue_client
import MemoryManagement.episodic_memory.episodic_memory_store as episodic_memory_store
import MemoryManagement.episodic_memory.summarizer as episodic_summarizer
import LLMEngine.workers.reflection_worker as reflection_worker
from GlobalHelpers.logger import get_logger, set_session_id, attach_session_file_handler

log = get_logger(__name__)

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def on_session_end(session_id: str) -> None:
    """
    Called when user types /stop, the session exits cleanly, or as the
    shutdown fallback in LLMEngine/cli.py's finally block (Ctrl+C /
    uncaught exception). Promotes important scratchpad state into
    semantic memory, writes a structured session summary into working
    memory, and writes an episodic memory row for this session — then
    wipes the scratchpad.

    Idempotent: LLMEngine/cli.py's clean /stop path and its finally-block
    fallback can both end up calling this for the same session_id (by
    design — the finally block is a safety net, not an alternative
    path). The active_sessions marker is what makes that safe: once a
    session has been closed once, is_session_active() returns False and
    every subsequent call is a fast no-op.
    """
    from Database import durable_jobs_db_client
    # CHANGED: A timed-out chunk still needs its session row on replay.
    if durable_jobs_db_client.has_pending_session_jobs("chunk", session_id):
        log.warning("Keeping session %s for pending durable chunk jobs.", session_id)
        return
    if not active_sessions_db_client.is_session_active(session_id):
        log.info("on_session_end(%s): session already closed — skipping duplicate call.", session_id)
        return

    # 1. Promote current goal if it exists
    goal = scratchpad.get_current_goal()
    if goal and len(goal) > 10:
        semantic_memory.store(
            text=f"User was working on: {goal}",
            importance=0.75,
            category="goals",
            source="session_end"
        )

    # 2. Promote completed subtasks as experience
    completed_subtasks = scratchpad.get_completed_subtasks()

    for task in completed_subtasks[:3]:
        if task and len(str(task)) > 5:
            semantic_memory.store(
                text=f"User completed task: {task}",
                importance=0.6,
                category="experience",
                source="session_end"
            )

    # 3. Promote any memory_updates the LLM explicitly set
    for update in scratchpad.get_memory_updates():
        # format is "type<insert>:data" or "type<update>:data"
        if isinstance(update, str) and ":" in update:
            _, data = update.split(":", 1)
            if data.strip():
                semantic_memory.store(
                    text=data.strip(),
                    importance=0.65,
                    category="other",
                    source="session_end"
                )

    # 4. Promote last error if it exists (useful for debugging context next session)
    last_error = scratchpad.get_last_error()
    if last_error:
        semantic_memory.store(
            text=f"User encountered an issue last session: {str(last_error)[:200]}",
            importance=0.5,
            category="experience",
            source="session_end"
        )

    # 5. Always persist a structured session summary into working memory
    # too, regardless of whether the LLM used the bridge tool mid-session.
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
        turn_count = active_sessions_db_client.get_turn_count(session_id)
        started_at = active_sessions_db_client.get_started_at(session_id) or _now()
        ended_at = _now()
        related_semantic_ids = session_memory_tracker.get_and_clear(session_id)
        chunk_summaries = active_sessions_db_client.get_chunk_summaries(session_id)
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
        if turn_count < 2 and not goal and not completed_subtasks:
            log.info(
                "Session %s had negligible activity (turn_count=%d, no goal, no completed subtasks) — "
                "skipping episodic memory write.",
                session_id, turn_count,
            )
            episode_id = None
        else:
            summary_result = episodic_summarizer.summarize_session(
                goal=goal,
                completed_subtasks=completed_subtasks,
                memory_updates=scratchpad.get_memory_updates(),
                last_error=last_error,
                turn_count=turn_count,
                chunk_summaries=chunk_summaries,
            )

            episode_id = episodic_memory_store.insert_episode(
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
            )
            if episode_id is None:
                log.warning("Failed to write episodic memory row for session %s.", session_id)
            else:
                # Queue this session for the Knowledge Graph sleep pipeline
                # BEFORE close_session() deletes active_sessions below —
                # this is the only remaining place the conversation text
                # and related_semantic_ids survive past this function.
                try:
                    conversation_text = (
                        "\n\n".join(chunk_summaries) if chunk_summaries
                        else render_conversation_snippet(
                            active_sessions_db_client.get_full_conversation(session_id)
                        )
                    )
                    kg_sleep_queue_client.enqueue_session(
                        session_id=session_id,
                        episodic_memory_id=episode_id,
                        semantic_memory_ids=related_semantic_ids,
                        conversation_text=conversation_text,
                    )
                except Exception:
                    log.exception(
                        "Failed to enqueue session %s for sleep processing (non-fatal).",
                        session_id,
                    )
    except Exception:
        log.exception("Failed to write episodic memory for session %s.", session_id)
        return
    # CHANGED: Keep the recovery marker when an episode write fails so its
    # snapshot survives for the next startup recovery sweep.
    if episode_id is None and (turn_count >= 2 or goal or completed_subtasks):
        log.warning("Retaining session %s for recovery after failed episode write.", session_id)
        return
    try:
        active_sessions_db_client.close_session(session_id)
    except Exception:
        log.exception("Failed to close active_sessions marker for session %s.", session_id)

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

    scratchpad.reset()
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


def on_session_start(session_id: str, user_query: str = "") -> None:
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
        attach_session_file_handler(session_id)
    except Exception:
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
        scratchpad.add_retrieved_context(context)
    log.info("Session %s started with semantic context.", session_id)
