"""Recover interrupted sessions from their persisted snapshots."""

from SessionManager import session_finalization, conversation_reconstructor
from datetime import datetime, timezone

import Database.sessions.active_sessions_db_client as active_sessions_db_client
import Database.knowledge_graph.kg_sleep_queue_db_client as kg_sleep_queue_db_client
import MemoryManagement.episodic_memory.episodic_memory_store as episodic_memory_store
import MemoryManagement.episodic_memory.episode_summarizer as episodic_summarizer
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def render_conversation_snippet(messages: list, max_chars: int = 8000) -> str:
    """Turns the raw {role, content} message list (as saved every turn by
    active_sessions_db_client.save_full_conversation) into a compact
    text snippet for the crash summarizer — used only when NO chunk
    summaries survived (crash happened within the first 5 turns, before
    the first chunk fired)."""
    if not messages:
        return ""
    lines = []
    for m in messages:
        role = m.get("role", "")
        content = m.get("content") or ""
        if role in ("user", "assistant") and content:
            lines.append(f"{role}: {content}")
    snippet = "\n".join(lines)
    return snippet[-max_chars:] if len(snippet) > max_chars else snippet


def recover_stale_sessions(current_session_id: str) -> None:
    """
    Sweeps active_sessions for rows still 'in_progress' that belong to a
    PREVIOUS process (crash, kill -9, power loss — anything that skipped
    on_session_end entirely). Each one is finalized as a best-effort
    'interrupted' episode using whatever chunk_summaries and
    full_conversation backup survived, so that session's history isn't
    silently lost.

    Best-effort throughout: a failure recovering one stale session is
    logged and skipped, never allowed to block startup or the sweep of
    other stale sessions.
    """
    try:
        stale_sessions = active_sessions_db_client.get_stale_sessions(exclude_session_id=current_session_id)
    except Exception:
        log.exception("Failed to query stale sessions for crash recovery (non-fatal).")
        return

    for stale in stale_sessions:
        try:
            from Database.jobs import durable_jobs_db_client
            if durable_jobs_db_client.blocking_session_jobs(stale["session_id"]):
                log.warning("Deferring recovery of %s until its chunks finish.", stale["session_id"])
                continue
            finalize_crashed_session(active_sessions_db_client.recovery_snapshot(stale["session_id"]))
        except Exception:
            log.exception(
                "Failed to finalize crashed session %s (non-fatal).",
                stale.get("session_id"),
            )


def finalize_crashed_session(stale_row: dict) -> None:
    """
    CHANGED: previously fell back to reading working_memory rows (which
    weren't even reliably session-scoped for this purpose). Now uses the
    richer active_sessions columns written live during the session:
      - chunk_summaries: rolling narrative notes, preferred when present
      - full_conversation: raw backup, used only if no chunk exists yet
      - related_semantic_memory_ids: now genuinely populated instead of
        always []  — this is the direct fix for the gap the previous
        version's docstring called an "acceptable loss".
    """
    stale_session_id = stale_row["session_id"]
    if session_finalization.resume_finalization(stale_session_id) is not None:
        return
    turn_count = int(stale_row.get("turn_count") or 0)

    chunk_summaries = conversation_reconstructor.recovered_narrative(stale_row)
    conversation_snippet = ""
    messages = stale_row.get("full_conversation") or []
    if not chunk_summaries:
        conversation_snippet = render_conversation_snippet(messages)
    elif all(isinstance(c, str) for c in stale_row.get("chunk_summaries") or []) and messages:
        # Pre-range backups only recorded five-turn summaries.
        starts = [i for i, m in enumerate(messages) if m.get("role") == "user"]
        if len(starts) > len(chunk_summaries) * 5:
            chunk_summaries.append(render_conversation_snippet(messages[starts[len(chunk_summaries)*5]:]))

    related_semantic_ids = stale_row.get("related_semantic_memory_ids") or []

    # BUG FIX: same fallback-always-fires issue as on_session_end — skip
    # writing an episode for a session that crashed before anything
    # actually happened (turn_count=0, no chunk summaries, no raw
    # conversation backup at all). A slightly lower bar than the clean
    # -exit gate (turn_count < 1, not < 2) since even one interrupted
    # turn before a crash is worth recording — it's turn_count=0 with
    # nothing recoverable at all that's pure noise.
    if turn_count < 1 and not chunk_summaries and not conversation_snippet:
        log.info(
            "Crashed session %s had no recoverable activity — skipping episodic memory write.",
            stale_session_id,
        )
        active_sessions_db_client.close_session(stale_session_id)
        return

    summary_result = episodic_summarizer.summarize_crashed(
        session_id=stale_session_id,
        chunk_summaries=chunk_summaries,
        full_conversation_snippet=conversation_snippet,
        turn_count=turn_count,
    )

    session_finalization.finalize_session(
        "\n\n".join(chunk_summaries) or conversation_snippet,
        session_id=stale_session_id,
        title=summary_result["title"],
        summary=summary_result["summary"],
        key_topics=summary_result.get("key_topics", []),
        start_time_iso=stale_row.get("started_at") or _now(),
        end_time_iso=stale_row.get("last_turn_at") or stale_row.get("started_at") or _now(),
        turn_count=turn_count,
        outcome="interrupted",
        related_semantic_memory_ids=related_semantic_ids,
        importance=0.4,
    )
