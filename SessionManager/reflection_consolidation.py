"""Review session reflections and promote durable directives after session end."""

import json

import Database.memory.working_memory_db_client as working_memory_db_client
from LLMEngine.llama_cpp_client import client as completion_client
from MemoryManagement.semantic_memory.semantic_memory_store import semantic_memory
from GlobalHelpers.config import settings
from GlobalHelpers.logger import get_logger

log = get_logger(__name__)

# Consolidation is optional and bounded so a failed model call cannot block closure.
_MIN_REFLECTIONS_TO_CONSOLIDATE = 2
_CONSOLIDATION_TIMEOUT = 45.0

_CONSOLIDATION_SYSTEM = """\
You are Seven's memory consolidation engine.

At session end you review ALL self-correction directives that were produced
during this session and decide which deserve to survive.

You will receive a list of directives, each with an id, text, scope,
specificity, confidence, actionable flag, and novel flag.

For each directive decide one of three outcomes:
  "keep"               — worth keeping in working memory as-is (cross-session
                         or project-level value, not worth promoting to permanent
                         semantic memory yet)
  "delete"             — noise: too session-specific, low-confidence, not
                         actionable, or already captured in semantic memory
  "promote_to_semantic" — high-value, user-level or project-level standing
                         preference that should be permanently remembered even
                         after working memory expires (e.g. "user always wants
                         concise answers", "user prefers bullet lists")

RULES:
- Every directive id in the input must appear in exactly one output list.
- Prefer "keep" over "delete" when uncertain — deleting is permanent.
- Only "promote_to_semantic" directives that are genuinely cross-session
  user preferences or standing behavioural patterns. Do not promote
  session-specific one-offs.
- Respond ONLY with valid JSON. No markdown, no explanation, no preamble.

OUTPUT FORMAT:
{
  "keep":               ["id1", "id2"],
  "delete":             ["id3"],
  "promote_to_semantic": ["id4"]
}"""


def _build_consolidation_user_content(rows: list) -> str:
    """
    Serialises the reflection rows into a compact numbered list for the
    consolidation LLM prompt. Only fields the model needs — id, directive
    text, and the 5 scoring fields. Reasoning is omitted (too verbose).
    """
    lines = [f"Total directives to review: {len(rows)}", ""]
    for i, row in enumerate(rows, 1):
        mem_id = row[0]
        value  = row[3]   # already JSON-decoded by _row_to_tuple
        if not isinstance(value, dict):
            continue
        lines.append(
            f"{i}. id={mem_id}\n"
            f"   directive:   {value.get('directive', '')}\n"
            f"   scope:       {value.get('scope', '?')}\n"
            f"   specificity: {value.get('specificity', '?')}\n"
            f"   confidence:  {value.get('confidence', '?')}\n"
            f"   actionable:  {value.get('actionable', '?')}\n"
            f"   novel:       {value.get('novel', '?')}"
        )
    return "\n".join(lines)


def consolidate_reflections(session_id: str) -> None:
    """
    Session-end consolidation pass for reflection rows.

    Fetches all memory_type='reflection' rows written during this session,
    makes ONE background LLM call to classify each as keep / delete /
    promote_to_semantic, then executes the decisions.

    Fully non-fatal — any exception at any point is caught and logged.
    Caller (on_session_end) must not depend on this succeeding.

    Skipped entirely when fewer than _MIN_REFLECTIONS_TO_CONSOLIDATE rows
    exist — no LLM call is made and nothing is touched.
    """
    try:
        rows = working_memory_db_client.get_by_type(session_id, "reflection")
    except Exception:
        log.exception("consolidate_reflections: failed to fetch rows (non-fatal).")
        return

    if not rows:
        log.debug("consolidate_reflections: no reflection rows for session %s — skipping.", session_id)
        return

    if len(rows) < _MIN_REFLECTIONS_TO_CONSOLIDATE:
        log.info(
            "consolidate_reflections: only %d reflection row(s) for session %s "
            "— below minimum %d, skipping consolidation LLM call.",
            len(rows), session_id, _MIN_REFLECTIONS_TO_CONSOLIDATE,
        )
        return

    log.info(
        "consolidate_reflections: reviewing %d reflection(s) for session %s.",
        len(rows), session_id,
    )

    # ----------------------------------------------------------------
    # Build a lookup so we can act on the LLM's decisions by id
    # ----------------------------------------------------------------
    row_by_id = {row[0]: row for row in rows}
    all_ids   = set(row_by_id.keys())

    # ----------------------------------------------------------------
    # LLM call
    # ----------------------------------------------------------------
    user_content = _build_consolidation_user_content(rows)
    try:
        response = completion_client.complete(
            {
                "model":    settings.background_llm_model,
                "messages": [
                    {"role": "system", "content": _CONSOLIDATION_SYSTEM},
                    {"role": "user",   "content": user_content},
                ],
                "temperature":          0.1,   # very low — this is a classification task
                "max_tokens":           512,
                # Constrain the local decoder. Unquoted UUIDs broke cleanup
                # even for a small set of otherwise valid directives.
                "response_format": {"type": "json_object", "schema": {
                    "type": "object",
                    "properties": {key: {"type": "array", "items": {"type": "string"}}
                                   for key in ("keep", "delete", "promote_to_semantic")},
                    "required": ["keep", "delete", "promote_to_semantic"],
                    "additionalProperties": False,
                }},
                "chat_template_kwargs": {"enable_thinking": False},
            },
            role    = "background",
            timeout = _CONSOLIDATION_TIMEOUT,
        )
        raw = response.content.strip()
    except Exception:
        log.exception(
            "consolidate_reflections: LLM call failed for session %s (non-fatal).",
            session_id,
        )
        return

    # Strip accidental markdown fences
    if raw.startswith("```"):
        raw = "\n".join(
            line for line in raw.splitlines()
            if not line.strip().startswith("```")
        ).strip()

    try:
        decisions = json.loads(raw)
    except json.JSONDecodeError:
        log.warning(
            "consolidate_reflections: invalid JSON for session %s, keeping directives.",
            session_id,
        )
        return

    if not isinstance(decisions, dict) or not all(
        isinstance(decisions.get(key), list) and all(isinstance(item, str) for item in decisions[key])
        for key in ("keep", "delete", "promote_to_semantic")
    ):
        log.warning(
            "consolidate_reflections: unexpected JSON type %s for session %s.",
            type(decisions), session_id,
        )
        return

    keep_ids    = set(decisions.get("keep",               []) or [])
    delete_ids  = set(decisions.get("delete",             []) or [])
    promote_ids = set(decisions.get("promote_to_semantic",[]) or [])

    # ----------------------------------------------------------------
    # Validate: every input id must appear in exactly one output list.
    # Any id the LLM omitted or put in multiple lists is treated as
    # "keep" (conservative default — deleting is permanent).
    # ----------------------------------------------------------------
    classified  = keep_ids | delete_ids | promote_ids
    duplicates  = (keep_ids & delete_ids) | (keep_ids & promote_ids) | (delete_ids & promote_ids)
    unclassified = all_ids - classified
    bad_ids      = (classified - all_ids) | duplicates   # hallucinated or duplicated

    if bad_ids:
        log.warning(
            "consolidate_reflections: LLM returned unknown/duplicate ids %s "
            "for session %s — ignoring them.",
            bad_ids, session_id,
        )
        # Remove bad ids from all three buckets; they stay untouched in working_memory
        keep_ids    -= bad_ids
        delete_ids  -= bad_ids
        promote_ids -= bad_ids

    if unclassified:
        log.warning(
            "consolidate_reflections: LLM omitted %d id(s) %s for session %s "
            "— defaulting to 'keep'.",
            len(unclassified), unclassified, session_id,
        )
        keep_ids |= unclassified

    # ----------------------------------------------------------------
    # Execute: delete
    # ----------------------------------------------------------------
    deleted_count = 0
    for mem_id in delete_ids:
        try:
            ok = working_memory_db_client.delete_working_memory(mem_id)
            if ok:
                deleted_count += 1
                row = row_by_id.get(mem_id)
                directive_text = ""
                if row and isinstance(row[3], dict):
                    directive_text = row[3].get("directive", "")[:60]
                log.info(
                    "consolidate_reflections: deleted [%s] \"%s\"",
                    mem_id[:8], directive_text,
                )
        except Exception:
            log.exception(
                "consolidate_reflections: delete failed for id %s (non-fatal).",
                mem_id,
            )

    # ----------------------------------------------------------------
    # Execute: promote_to_semantic
    # ----------------------------------------------------------------
    promoted_count = 0
    for mem_id in promote_ids:
        row = row_by_id.get(mem_id)
        if not row:
            continue
        value = row[3]
        if not isinstance(value, dict):
            continue
        directive_text = str(value.get("directive") or "").strip()
        from MemoryManagement.semantic_memory import memory_promotion_policy as promotion
        if not promotion.is_eligible_for_promotion(directive_text, "reflection_consolidation", value.get("scope", "session")):
            continue
        confidence = value.get("confidence", 0.5)
        try:
            importance = max(0.4, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            importance = 0.6

        try:
            mem_id_semantic = semantic_memory.store(
                text       = directive_text,
                importance = importance,
                category   = "behavioral_directive",
                source     = "reflection_consolidation",
            )
            if mem_id_semantic:
                promoted_count += 1
                log.info(
                    "consolidate_reflections: promoted [%s] to semantic memory "
                    "(importance=%.2f): \"%s\"",
                    mem_id[:8], importance, directive_text[:60],
                )
            else:
                log.warning(
                    "consolidate_reflections: semantic store returned None for [%s].",
                    mem_id[:8],
                )
        except Exception:
            log.exception(
                "consolidate_reflections: semantic promotion failed for id %s (non-fatal).",
                mem_id,
            )

    log.info(
        "consolidate_reflections: session %s — kept %d, deleted %d, promoted %d of %d reflection(s).",
        session_id,
        len(keep_ids),
        deleted_count,
        promoted_count,
        len(rows),
    )
