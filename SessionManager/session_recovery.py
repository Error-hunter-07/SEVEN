"""Recover interrupted sessions from their persisted snapshots."""

from datetime import datetime, timezone

import Database.active_sessions_db_client as active_sessions_db_client
import Database.knowledge_graph.kg_sleep_queue_client as kg_sleep_queue_client
import MemoryManagement.episodic_memory.episodic_memory_store as episodic_memory_store
import MemoryManagement.episodic_memory.summarizer as episodic_summarizer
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
            from Database import durable_jobs_db_client
            if durable_jobs_db_client.has_pending_session_jobs("chunk", stale["session_id"]):
                log.warning("Deferring recovery of %s until its chunks finish.", stale["session_id"])
                continue
            finalize_crashed_session(stale)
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
    turn_count = int(stale_row.get("turn_count") or 0)

    chunk_summaries = stale_row.get("chunk_summaries") or []
    conversation_snippet = ""
    if not chunk_summaries:
        conversation_snippet = render_conversation_snippet(stale_row.get("full_conversation") or [])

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

    episode_id = episodic_memory_store.insert_episode(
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
    if episode_id is None:
        log.warning("Failed to write recovered episodic memory row for crashed session %s.", stale_session_id)
    else:
        log.warning(
            "Recovered crashed session %s as an interrupted episode (%d turns, %d chunk summaries, %d linked facts).",
            stale_session_id, turn_count, len(chunk_summaries), len(related_semantic_ids),
        )
        # Queue the recovered session too — a crash shouldn't leave it
        # permanently invisible to the sleep pipeline just because it
        # never reached a clean on_session_end.
        try:
            conversation_text = (
                "\n\n".join(chunk_summaries) if chunk_summaries else conversation_snippet
            )
            kg_sleep_queue_client.enqueue_session(
                session_id=stale_session_id,
                episodic_memory_id=episode_id,
                semantic_memory_ids=related_semantic_ids,
                conversation_text=conversation_text,
            )
        except Exception:
            log.exception(
                "Failed to enqueue crashed session %s for sleep processing (non-fatal).",
                stale_session_id,
            )

    active_sessions_db_client.close_session(stale_session_id)
