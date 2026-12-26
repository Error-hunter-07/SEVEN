# SEVEN — Tool Architecture

SEVEN's tool system lets the LLM interact with its memory layers, scratchpad, and knowledge graph without touching any storage backend directly. The LLM emits tool calls in its response, the system executes them, and feeds results back — all within a single turn.

The system supports two tool-call formats simultaneously: native OpenAI-style function calling (preferred) and tag-based `<tool_call>` parsing (fallback for local models that don't support native tool calling).

![ToolCallFlowDiagram](./ToolCallFlowDiagram.png)

---

## Overview

Every tool follows the same pattern:

```
LLM emits tool call → ToolCalling parses it → ToolCalling dispatches to registered function
  → Function executes (reads/writes SQLite or ChromaDB) → Result returned to LLM
```

The LLM never touches a database, file system, or API directly. All storage access goes through bridge modules in `Tools/` that translate tool calls into safe database operations.

---

## Tool registration

`ToolCalling/tool_registry.py` implements lookup and registration.
`tool_catalog.py` declares the tools, their parameters, callable implementations
and persistent write policies. `tool_definition.py` defines the shared `Tool` dataclass.

## Tool call formats

### Native (OpenAI function calling)

The primary format. The LLM server returns tool calls as a structured list in the response:

```json
{
  "message": {
    "content": "",
    "tool_calls": [
      {
        "id": "call_abc123",
        "type": "function",
        "function": {
          "name": "store_semantic_memory",
          "arguments": "{\"text\": \"User prefers Python\", \"importance\": 0.7}"
        }
      }
    ]
  },
  "finish_reason": "tool_calls"
}
```

Parsed directly from the API response in `llm_client.py`.

### Tag-based (fallback)

For local models that don't support native function calling. The LLM emits tool calls as text tags in its content:

```xml
<tool_call>
{"tool": "store_semantic_memory", "arguments": {"text": "User prefers Python"}}
</tool_call>
```

Parsed by `ToolCalling/tool_call_parser.py` using regex. Supports both canonical `<tool_call>` and pipe-delimited `<|tool_call|>` variants that some local model chat templates produce.

**Priority**: native calls are always processed first. Tag-based calls are processed from the text content afterward.

---

## Tool call lifecycle

1. `tool_executor.py` checks permissions, parses arguments and deduplicates equivalent
   calls in a batch. It preserves the response IDs required by the model protocol.
2. For persistent actions, `tool_execution_service.py` claims an execution for the
   turn, tool and normalized arguments. A repeat gets its stored outcome.
3. `SQLiteWritePolicy` commits the working-memory change and its receipt together.
   Scratchpad confirmations run after commit. `VectorWritePolicy` checks explicit
   save intent, supplies a stable ID and reconciles uncertain outcomes by lookup.
4. The agent receives structured results and chooses its next action. The CLI can
   recover an interrupted response with `/resume` without dispatching the writes again.

## Tool catalog

### Scratchpad tools

Bridge to the in-memory scratchpad (`MemoryManagement/shortterm_memory/scratchpad.py`).

| Tool | Parameters | Description |
|------|-----------|-------------|
| `update_scratchpad_state` | `section`, `key`, `value` | Update planning/execution/reflection state |
| `get_scratchpad_state` | — | Return full scratchpad state dict |
| `update_scratchpad_summary` | `summary_text` | Append to conversation summary |
| `get_scratchpad_retrieved_context` | `working_memory_only`, `include_tool_outputs`, `include_all_working_memory` | Pull context into scratchpad |

**Allowed sections and keys:**

| Section | Keys |
|---------|------|
| `planning` | `current_goal`, `subtasks`, `completed_subtasks`, `current_step`, `next_action` |
| `execution` | `active_tool`, `retry_count`, `last_error` |
| `reflection` | `seven_notes` |
| `tool_outputs` | any string key (dynamic tool names) |

### Working memory tools

Bridge to SQLite working memory (`Database/memory/working_memory_db_client.py`).

| Tool | Parameters | Description |
|------|-----------|-------------|
| `add_scratchpad_memory_update` | `memory_type`, `key`, `value`, `priority`, `relevance`, `source`, `tags`, `memory_id`, `update` | Insert or update a working memory entry |

The LLM-facing name is historical — this writes to working_memory, not the scratchpad. The scratchpad just tracks the audit trail.

Internal functions (`insert_working_memory`, `update_working_memory`, `get_working_memory`) are also called by `session_lifecycle` and `reflection_worker` but are NOT directly exposed to the LLM via the registry.

### Semantic memory tools

Bridge to ChromaDB semantic memory (`MemoryManagement/semantic_memory/semantic_memory_store.py`).

| Tool | Parameters | Description |
|------|-----------|-------------|
| `store_semantic_memory` | `text`, `importance`, `category`, `polarity` | Save a durable fact about the user |
| `search_semantic_memory` | `query`, `k` | Search for standing facts by similarity |

The semantic store compares candidate claims and versions corrections. See
[semantic memory](MemoryArchitecture.md#4-semantic-memory) for details.

### Episodic memory tools

Bridge to ChromaDB episodic memory (`MemoryManagement/episodic_memory/episodic_memory_store.py`).

| Tool | Parameters | Description |
|------|-----------|-------------|
| `search_episodic_memory` | `query`, `k` | Semantic search over past session summaries |
| `browse_episodic_memory` | `mode`, `query`, `limit`, `session_id`, `within_days` | Browse by access pattern (recent/oldest/semantic/by_session) |

A deterministic trigger (`LLMEngine/episodic_trigger.py`) also calls the same search logic automatically for recall-shaped phrasing ("last time", "we discussed") before the LLM ever sees the message.

### Knowledge Graph tools

Bridge to the KG query service (`KnowledgeGraph/kg_query_service.py`).

| Tool | Parameters | Description |
|------|-----------|-------------|
| `query_knowledge_graph` | `query` | Look up entities and their relationships |

Uses 4 candidate generation methods (exact name, alias, keyword, semantic) fused via Reciprocal Rank Fusion.

---

## Tool schema generation

`tool_schema.py` reads callable annotations and defaults, falling back to parameter
descriptions. Required arguments come from the callable signature.

## Results and errors

`tool_result.py` serializes status, message, data, error code, retryability, record ID
and a truncation flag. Large results shorten the data field before JSON encoding.
An absent write confirmation is a failure. Unknown execution states require verification.

`LLMEngine/response_parser.py` strips tool tags before storing messages.
`LLMEngine/terminal_formatter.py` adds ANSI formatting only when the CLI prints the answer.
See the [architecture guide](Architecture.md) for execution contracts.
