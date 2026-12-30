"""SEVEN tool definitions, schemas and persistent write policies."""
from .execution_policies.sqlite_write_policy import SQLiteWritePolicy
from .execution_policies.vector_write_policy import VectorWritePolicy
from .tool_registry import ToolRegistry
from ToolCalling.tool_definition import Tool
import Tools.scratchpad_tool as scratchpad_tool
import Tools.working_memory_tool as working_memory_tool
import Tools.semantic_memory_tool as semantic_memory_tool
import Tools.episodic_memory_tool as episodic_memory_tool
import Tools.kg_query_tool as kg_query_tool

registry = ToolRegistry()


registry.register(
    Tool(
        name="update_scratchpad_summary",
        tags=("summary","summarize"),
        domain="memory", capability="scratchpad.session",
        description="Appends text to the scratchpad conversation summary.",
        parameters={"summary_text": "str - The summary text to append."},
        func=scratchpad_tool.update_scratchpad_summary
    )
)


registry.register(
    Tool(
        name="update_scratchpad_state",
        domain="memory", capability="scratchpad.session",
        description=(
            "Updates a single key inside the scratchpad state. "
            "Use this to track goals, steps, notes, errors, and active tools. "
            "Valid sections and their keys — "
            "planning: current_goal, subtasks, completed_subtasks, current_step, next_action. "
            "execution: active_tool, retry_count, last_error. "
            "reflection: seven_notes. "
            "tool_outputs: any tool name as key."
        ),
        parameters={
            "section": "str - one of: 'planning', 'execution', 'reflection', 'tool_outputs'",
            "key": "str - the key within the section (e.g. 'current_goal', 'last_error')",
            "value": "any - the value to set"
        },
        func=scratchpad_tool.update_scratchpad_state
    )
)


registry.register(
    Tool(
        name="get_scratchpad_state",
        domain="memory", capability="scratchpad.session",
        description="Returns the full current scratchpad state including planning, execution, reflection, and tool_outputs sections.",
        parameters={},
        func=scratchpad_tool.get_scratchpad_state
    )
)


registry.register(
    Tool(
        name="add_scratchpad_memory_update",
        tags=("working memory","session","note","my name","i like","i prefer","i am","remember","मेरा नाम"),
        domain="memory", capability="scratchpad.session",
        execution_policy=SQLiteWritePolicy(),
        description=(
                "Inserts or updates a working memory entry. "
                "Default to update=False (insert) for anything new. "
                "Only set update=True if you already hold a real memory_id returned "
                "from a previous get_working_memory or get_all_working_memory call — "
                "never guess or invent a memory_id."
            ),
        parameters={
            "memory_type": "str - always pass 'working_memory'",
            "key": "str - the key name for this memory entry",
            "value": "str - the content to store",
            "priority": "float - 0.0 to 1.0, default 0.5",
            "relevance": "float - 0.0 to 1.0, default 0.5",
            "source": "str - optional, where this memory comes from",
            "tags": "str - optional, comma-separated tags",
            "memory_id": "str - only required when update=True",
            "update": "bool - False to insert, True to update"
        },
        func=working_memory_tool.add_scratchpad_memory_update_flat
    )
)


registry.register(
    Tool(
        name="get_scratchpad_retrieved_context",
        tags=("context","recall","remember"),
        domain="memory", capability="scratchpad.session",
        description="Fetches memory context into the scratchpad. Use to pull working memory before reasoning over it.",
        parameters={
            "working_memory_only": "bool - True to fetch the latest working memory row",
            "include_tool_outputs": "bool - True to include the current tool outputs in context",
            "include_all_working_memory": "bool - True to fetch all working memory for the current session"
        },
        func=scratchpad_tool.get_scratchpad_retrieved_context
    )
)


# ── Semantic memory tools ────────────────────────────────────────────────────
# LLM accesses long-term memory only through these bridge tools.
# It never touches ChromaDB or the embedding model directly.

registry.register(
    Tool(
        name="store_semantic_memory",
        domain="memory", capability="memory.explicit",
        execution_policy=VectorWritePolicy(),
        description=(
            "Save an important long-term memory fact about the user. "
            "Use this when the user shares something worth remembering across sessions: "
            "their background, goals, skills, preferences, or experiences. "
            "Write the memory as a single self-contained sentence about the user. "
            "Do NOT store one-off commands, greetings, or temporary task context."
        ),
        parameters={
            "text":       "str - A self-contained fact sentence about the user.",
            "importance": "float - 0.0 to 1.0. Use 0.8+ for identity/goals, 0.5 for general info.",
            "category":   "str - One of: identity, education, interests, goals, preferences, experience, relationships, other.",
            "polarity":   "str - One of: positive (user likes/wants), negative (user dislikes/avoids), neutral (factual)."
        },
        func=semantic_memory_tool.store_semantic_memory
    )
)


registry.register(
    Tool(
        name="search_semantic_memory",
        tags=("remember","recall","memory","my","mine","preferences","know about","याद","मेरा","मेरी"),
        domain="memory", capability="memory.recall",
        description=(
            "Search long-term memory for a SINGLE STANDING FACT about the user — "
            "their background, skills, preferences, or a specific piece of information. "
            "Use this for fact-lookup questions (\"what's my budget\", \"what do I do for work\"). "
            "Do NOT use this to recall what happened in a past conversation, what was decided, "
            "or what alternatives were considered — use search_episodic_memory for that instead. "
            "Returns the most relevant stored facts."
        ),
        parameters={
            "query": "str - The topic or question to search memory for. E.g. 'user programming skills'.",
            "k":     "int - Number of memories to return (default 5, max 10)."
        },
        func=semantic_memory_tool.search_semantic_memory
    )
)


# ── Episodic memory tool ─────────────────────────────────────────────────────
# LLM accesses episodic memory only through this bridge tool. It never
# touches the episodic Chroma collection directly. A deterministic
# trigger (LLMEngine/episodic_trigger.py) also calls the same underlying
# search-and-compile logic automatically for obvious recall-shaped
# phrasing — this tool is the fallback for everything that trigger
# doesn't catch (e.g. a natural question that doesn't use "last time"/
# "we discussed" phrasing but still needs episodic recall).

registry.register(
    Tool(
        name="search_episodic_memory",
        tags=("conversation","conversations","discussed","previous","last time","yesterday","recall","spoke","talked","बात"),
        domain="memory", capability="memory.recall",
        description=(
            "Recall what happened in a PAST CONVERSATION — a process, decision, sequence of "
            "events, or the reasoning behind a choice. Use this when the user asks what was "
            "discussed, what was decided and why, what alternatives were considered, or wants "
            "you to continue/recall a specific past session (e.g. \"what design were we "
            "considering for the website\", \"what did we decide about the trip budget\"). "
            "Do NOT use this for a single standing fact about the user (e.g. their name, a "
            "preference, a number) — use search_semantic_memory for that instead. "
            "Returns matched session summaries along with any specific facts tied to them."
        ),
        parameters={
            "query": "str - What to recall, e.g. 'website design for Rema's tutorial'.",
            "k":     "int - Max number of past sessions to return (default 3)."
        },
        func=episodic_memory_tool.search_episodic_memory
    )
)


registry.register(
    Tool(
        name="browse_episodic_memory",
        tags=("yesterday","sessions","conversation","history","last week","कल"),
        domain="memory", capability="memory.recall",
        description=(
            "Browse episodic memory by a specific access pattern instead of a topic search — "
            "use this when the user wants recent history, the earliest sessions, everything "
            "from a specific past session, or a time-bounded slice (e.g. \"what have we talked "
            "about this week\", \"what was the very first thing we discussed\", \"show me "
            "everything from that session\"). For topic-based recall, use search_episodic_memory "
            "instead."
        ),
        parameters={
            "mode":        "str - One of: 'recent' (default, newest first), 'oldest' (earliest first), 'semantic' (topic search, requires query), 'by_session' (all episodes for one session, requires session_id).",
            "query":       "str - Search text, only used when mode='semantic'.",
            "limit":       "int - Max episodes to return, default 5.",
            "session_id":  "str - A specific session's id, only used when mode='by_session'.",
            "within_days": "int - Optional, only consider episodes from the last N days. Works with any mode.",
        },
        func=episodic_memory_tool.browse_episodic_memory
    )
)

# KnowledgeGraph Tools

registry.register(
    Tool(
        name="query_knowledge_graph",
        tags=("relationship","related","who","connection","graph","कौन"),
        domain="memory", capability="memory.recall",
        description=(
            "Look up ENTITIES and their RELATIONSHIPS in the Knowledge Graph — "
            "e.g. \"who is Mira\", \"what does Seven know about the lighthouse\", "
            "\"how are X and Y connected\". Returns the matched entity/entities "
            "plus their existing edges to other entities. "
            "Do NOT use this for a single standing fact about the user — use "
            "search_semantic_memory for that. Do NOT use this to recall what "
            "happened in a past conversation — use search_episodic_memory for "
            "that. Use this specifically when the question is about an entity's "
            "identity or how entities relate to each other."
        ),
        parameters={
            "query": "str - The entity or relationship question to search the graph for."
        },
        func=kg_query_tool.query_knowledge_graph_tool
    )
)

# Register local domains after memory definitions to retain stable ordering.
from . import builtins_catalog
builtins_catalog.register(registry)
from . import desktop_catalog
desktop_catalog.register(registry)
from . import domain_catalog
domain_catalog.register(registry)
