"""
Called by the semantic extraction worker for each durable batch.
Takes the raw user message + assistant reply, calls the local LLM to extract
1-3 distilled facts, then stores them via SemanticMemory.

Extraction is a SEPARATE small LLM call — not part of the main conversation.
We NEVER embed raw chat logs.  We embed distilled fact sentences only.

All calls route through LLMEngine.request_scheduler, since the local server
runs --parallel 1 and can't process concurrent requests; going through the
shared lock keeps this extractor's calls from racing the main chat turn or
the episodic summarizer/chunk-summarizer.
"""

from __future__ import annotations

import json
from LLMEngine.completion_client import CompletionError
from MemoryManagement.semantic_memory import memory_promotion_policy as promotion

from MemoryManagement.semantic_memory.semantic_memory_store import semantic_memory  # FIX 2: singleton
from GlobalHelpers.logger import get_logger
from GlobalHelpers.config import settings
from LLMEngine.llama_cpp_client import client as completion_client

log = get_logger(__name__)

# ── Extraction prompt ────────────────────────────────────────────────────────

_EXTRACTION_SYSTEM = """You are a memory extraction assistant.
Given a conversation snippet, extract 1 to 3 important, self-contained facts about the USER that are worth remembering long-term.

Rules:
- Write each fact as a single, complete sentence about the user.
- Only extract facts that would still be useful months later.
- Use only lasting user statements. Skip session instructions, questions, failed actions and private notes.
- Skip greetings, filler, one-off commands, and tool call outputs.
- Do NOT extract facts about yourself (Seven) or general knowledge.
- Assign an importance score 0.0–1.0 (1.0 = critical identity/preference, 0.5 = moderately useful).
- Assign a category: one of: identity, education, interests, goals, preferences, experience, relationships, other.
- For repeated corrections within this batch use the latest explicit value.
- Include scope (user or project), subject, attribute, value, unit and period.
  Preserve project names and dates. Use empty strings for unknown fields.
  Set correction to true only when the user explicitly revises a previous fact.
- Assign a polarity: "positive" (user likes/wants/prefers), "negative" (user dislikes/opposes/avoids), or "neutral" (factual, no preference signal).

Respond ONLY with a valid JSON array. No explanation, no markdown fences.

Example output:
[
  {"memory": "User dislikes Python.", "importance": 0.6, "category": "preferences", "polarity": "negative"},
  {"memory": "User is learning Java and C++.", "importance": 0.70, "category": "interests", "polarity": "neutral"}
]

If there is nothing worth remembering, respond with an empty array: []
"""

def extract_and_store_batch(turns: list[tuple[str, str]], strict=False, session_id=None, job_id=None) -> None:
    """Extract facts from an ordered batch in one model request."""
    turns = [t for t in turns if t[0] and not promotion.is_temporary_instruction(t[0])]
    if not turns:
        return

    # Share the prompt budget so a long final reply cannot erase earlier turns.
    snippets = [f"User: {u}\nAssistant: {_strip_tool_calls(a)}" for u, a in turns]
    remaining = 6000 - (len(snippets) - 1)
    for count, index in enumerate(sorted(range(len(snippets)), key=lambda i: len(snippets[i]))):
        limit = remaining // (len(snippets) - count)
        snippets[index] = snippets[index][:limit]
        remaining -= len(snippets[index])
    conversation_snippet = "\n".join(snippets)

    # CHANGED: Durable jobs must distinguish an empty result from a failed
    # request so the queue can retry the latter after a restart.
    from Database.jobs import job_results_db_client as results
    from MemoryManagement.semantic_memory.memory_write_context import execution_id
    import uuid
    facts = results.get_result(job_id) if job_id else None
    if facts is None:
        facts = _extract_facts_from_snippet(conversation_snippet, strict=strict)
        if strict:
            for item in facts:
                if not isinstance(item.get("memory"), str) or not item["memory"].strip():
                    raise ValueError("Missing memory text")
                if not 0 <= float(item.get("importance", 0.5)) <= 1:
                    raise ValueError("Invalid importance")
                if item.get("scope", "user") not in ("user", "project", "session"):
                    raise ValueError("Invalid scope")
        if job_id:
            facts = results.save_result(job_id, facts)
    for index, fact in enumerate(facts):
        memory_text = fact.get("memory", "").strip()
        if not promotion.is_eligible_for_promotion(memory_text, "conversation", fact.get("scope", "user")):
            continue
        # Stable IDs make a crash between vector writes safe to replay.
        token = execution_id.set(uuid.uuid5(uuid.NAMESPACE_URL, f"seven/extraction/{job_id}/{index}").hex
                                 if job_id else None)
        try:
            stored = semantic_memory.store(
                text=memory_text,
                importance=float(fact.get("importance", 0.5)),
                category=fact.get("category", "other"),
                polarity=fact.get("polarity", "neutral"),
                source="conversation", fact=fact, session_id=session_id,
            )
        finally:
            execution_id.reset(token)
        if strict and stored is None:
            raise RuntimeError("Semantic memory write failed")

# Refactor _extract_facts to take a pre-built snippet, so both
# extract_and_store and extract_and_store_batch can share it:
def _extract_facts_from_snippet(conversation_snippet: str, strict=False) -> list[dict]:
    try:
        response = completion_client.complete(
            {
                "model": settings.background_llm_model,
                "messages": [
                    {"role": "system", "content": _EXTRACTION_SYSTEM},
                    {"role": "user", "content": conversation_snippet},
                ],
                "temperature": 0.1,
                "max_tokens": 512,
                "chat_template_kwargs": {"enable_thinking": False},
            },
            role="background",
            timeout=30,
        )
        if getattr(response, "finish_reason", None) == "length":
            raise ValueError("Incomplete extraction")
        raw_text = response.content
        return _parse_json_array(raw_text, strict=strict)
    except CompletionError as e:
        log.error("LLM call failed: %s", e, exc_info=True)
        if strict:
            raise
        return []
    except Exception as e:
        log.error("Unexpected error: %s", e, exc_info=True)
        if strict:
            raise
        return []

def extract_and_store(user_message: str, assistant_reply: str) -> None:
    """
    Single-turn compatibility entry point.
    """
    extract_and_store_batch([(user_message, assistant_reply)])


def _strip_tool_calls(text: str) -> str:
    """Removing <tool_call>...</tool_call> blocks before sending to extractor."""
    import re
    return re.sub(r"<tool_call>.*?</tool_call>", "", text, flags=re.DOTALL).strip()


def _parse_json_array(text: str, strict=False) -> list[dict]:
    """Parsing the LLM response as a JSON array. Returns [] on any failure."""
    text = text.strip()
    # Strip accidental markdown fences
    if text.startswith("```"):
        text = "\n".join(
            line for line in text.splitlines()
            if not line.strip().startswith("```")
        ).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            if strict and any(not isinstance(item, dict) for item in parsed):
                raise ValueError("Invalid extraction item")
            return [item for item in parsed if isinstance(item, dict)]
        if strict:
            raise ValueError("Expected extraction array")
        return []
    except json.JSONDecodeError as e:
        log.warning("JSON parse failed: %s — raw: %s", e, text[:200])
        if strict:
            raise
        return []
