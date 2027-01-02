"""Bounded deterministic routing. Relevance never grants permission."""

import json
import re

from .permissions import evaluate
from .tool_schema import build_tool_schema


def matches(query, tag):
    # Keep punctuation for arithmetic and Hindi vowel marks for whole phrases.
    return re.search(r"(?<!\w)" + re.escape(tag) + r"(?!\w)", query) is not None


def current_store_offer(query):
    """A current giveaway lookup needs external evidence, not just today's date."""
    text = query.casefold()
    return bool(
        re.search(r"\bepic(?: games)?(?: store)?\b", text)
        and re.search(r"\b(?:free games?|giveaways?|games? (?:is |are )?free)\b", text)
        and re.search(r"\b(?:today|currently|now|this week|current|latest)\b", text)
    )


def select(
    query, tools, *, explicit=False, previous="", budget=8500, limit=10, completed=(),
    discovery=None,
):
    # Only read dependencies may be added after successful operations.
    follow = {
        "search_files": "get_file_metadata",
        "web_search": "read_webpage",
        "search_youtube": "get_youtube_transcript",
        "list_directory": "read_file",
        "create_file": "read_file",
        "set_volume": "get_volume",
        "create_task": "list_items",
        "create_reminder": "list_items",
        "start_timer": "list_items",
    }
    related = {follow[name] for name in completed if name in follow}
    # A successful lookup can expose a rendered read. Selection still checks
    # the separate Browser switch and the executor prompts for the exact URL.
    if {"web_search", "read_webpage"}.intersection(completed):
        related.add("browse_page")
    from .research import research_tools
    scope = research_tools(query) if not explicit else None
    if scope:
        tools = [tool for tool in tools if tool.name in scope]
    query = " ".join(query.casefold().split())
    if len(query.split()) <= 6 and any(
        matches(query, w)
        for w in ("it", "again", "instead", "that", "also", "और", "फिर")
    ):
        query += " " + previous.casefold()[:500]
    intent = {"web_search"} if current_store_offer(query) else set()
    for pattern, names in [
        (
            r"\b(notes?|tasks?|reminders?|routines?|timers?)\b|नोट|याद दिलाना",
            "list_items",
        ),
        (r"(delete|remove).*notes?|नोट.*हटा", "delete_note"),
        (r"close |minimi[sz]e |maximi[sz]e |focus |window|बंद करो", "list_running_apps"),
        (r"compare.*(images|photos|pictures)|तस्वीर.*तुलना", "compare_images"),
        (r"open.*(desktop|downloads|documents)|डेस्कटॉप", "open_folder"),
        (r"snooze.*reminder", "snooze_reminder"),
        (r"बंद करो", "close_application"),
    ]:
        if re.search(pattern, query):
            intent.add(names)
    if scope:
        intent.update(scope)
    planning_tools = {"update_scratchpad_state", "get_scratchpad_state"}
    eligible = [t for t in tools if evaluate(t) != "deny"
                and (explicit or t.capability != "memory.explicit")
                and not (discovery and t.name in planning_tools)]
    scores = discovery.rank(eligible) if discovery else {}
    ranked = []
    for tool in eligible:
        score = sum(1 for tag in tool.tags if matches(query, tag))
        score += scores.get(tool.name, 0)
        if tool.capability.startswith("extension.") and matches(
            query, tool.name.replace("_", " ")
        ):
            score += 5
        if tool.name in intent:
            score += 8
        if tool.name in related and tool.execution_policy is None:
            score += 3
        if tool.name == "calculate" and re.search(r"\d\s*[-+*/%^]\s*\d", query):
            score += 2
        if tool.name in planning_tools:
            score += 50
        if tool.name == "store_semantic_memory" and explicit:
            score += 100
        if matches(query, tool.name):
            score += 20
        if score:
            ranked.append((-score, tool.name, tool))
    selected = set()
    for _, name, tool in sorted(ranked)[:20]:
        # Byte limit is deterministic across local tokenizers. Full payload
        # validation still runs against the configured context window.
        size = (
            len(
                json.dumps(
                    [
                        name,
                        tool.description,
                        build_tool_schema(tool.parameters, tool.func),
                    ]
                ).encode()
            )
            + 100
        )
        if len(selected) < limit and size <= budget:
            selected.add(name)
            budget -= size
    return frozenset(selected)
