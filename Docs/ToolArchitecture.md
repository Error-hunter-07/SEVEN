# SEVEN tool architecture

![Tool call flow](ToolCallFlow.png)

## Protocols

The agent accepts native structured tool calls and standalone text envelopes. The text parser requires matching opening and closing tags and valid JSON. A tool-call example embedded in prose or a Markdown fence is not dispatched.

```xml
<tool_call>
{"tool": "search_semantic_memory", "arguments": {"query": "holiday budget"}}
</tool_call>
```

Native call IDs are treated as opaque identifiers. Tool results are returned in the corresponding protocol format. Tool output is bounded and structured results carry status and failure information.

## Execution

1. The agent checks iteration, call-count and repeated-call limits.
2. The executor checks the registered tool name, allowed planning phase and arguments.
3. The catalog selects the callable and any persistent execution policy.
4. Persistent writes claim a journal record for the turn and normalized arguments. A repeated confirmed write can reuse its result. An uncertain write requires reconciliation.
5. The result is appended to the agent context. Execution progress is recorded separately from the scratchpad plan.

## Registered tools

| Tool | Purpose |
| --- | --- |
| `update_scratchpad_summary` | Update the scratchpad summary |
| `update_scratchpad_state` | Update an allowed state field |
| `get_scratchpad_state` | Read the current scratchpad state |
| `add_scratchpad_memory_update` | Insert or update a session working note |
| `get_scratchpad_retrieved_context` | Retrieve memory context through the scratchpad bridge |
| `store_semantic_memory` | Store an explicitly requested durable fact |
| `search_semantic_memory` | Search current semantic facts |
| `search_episodic_memory` | Search episode summaries |
| `browse_episodic_memory` | Browse episodes by time, session or search mode |
| `query_knowledge_graph` | Retrieve bounded graph context and supporting evidence |
| `get_datetime` | Local or IANA time zone date, weekday and offset |
| `calculate` | Bounded arithmetic. Use * 0.18 for 18 percent. % means remainder |
| `convert_units` | Length, weight, duration, storage and temperature |
| `get_system_info` | Operating system, processor and RAM |
| `get_system_usage` | Current CPU and RAM usage |
| `get_battery_status` | Charge and power connection when available |
| `get_disk_usage` | Home drive capacity and free space |

See the [memory catalog](../ToolCalling/tool_catalog.py), [local catalog](../ToolCalling/builtins_catalog.py), [permissions](ToolPermissions.md), [routing](ToolOrchestration.md) and [execution](ToolExecution.md).

## Failure and recovery

Invalid arguments, denied operations and failed writes produce a structured failure. SQLite write policies coordinate the write and receipt in one transaction. Vector writes use stable IDs for reconciliation. After an interruption, `/resume` checks recorded outcomes before generating a response with tools disabled.

![Agent execution and prompt assembly](AgentExecutionAndPromptAssembly.png)

See [session flow](SessionFlow.md) for turn persistence and [memory architecture](MemoryArchitecture.md) for storage behavior.
