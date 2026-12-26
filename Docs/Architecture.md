# SEVEN architecture and contribution guide

The CLI enters [the application context](../Runtime/application.py) once and delegates chat to
[AgentTurnService](../LLMEngine/agent_turn_service.py). The service returns plain text.
A frontend can share the same entry point without importing terminal presentation code.

- [Session lifecycle and recovery](SessionFlow.md)
- [Memory and maintenance](MemoryArchitecture.md)
- [Tool execution and recovery](ToolArchitecture.md)

## SQLite ownership

[local_db.py](../Database/local_db.py) owns connections, transaction scopes, schema definitions
and startup initialization. Add one `_ensure_<table>_schema` function per table, keep its
indexes together and register the initializer in dependency order. Use the exact table name
for `<table>_db_client.py`. Each table has one writer.

| Package in `Database/` | Tables |
| --- | --- |
| `sessions` | `active_sessions`, `session_turns`, `session_finalizations` |
| `agent` | `agent_turns`, `tool_executions` |
| `jobs` | `durable_jobs`, `chunk_receipts` |
| `memory` | `working_memory`, `episode_archive` |
| `knowledge_graph` | `kg_nodes`, `kg_edges`, `kg_node_aliases`, `kg_node_keywords`, `kg_memory_nodes`, `kg_graph_logs`, `kg_sleep_queue` |

A client can read related tables in a join. Delegate updates to the client responsible for
each table. `kg_db_client.py` re-exports graph operations for consumers that need several clients.
Database clients must not import workers, runtime orchestration, tools or memory services.

Keep SQL inside the database package. The operation that requires several writes to succeed
together owns the transaction. For example, [chunk persistence](../MemoryManagement/episodic_memory/chunk_persistence.py)
writes the summary and receipt within one `atomic_transaction()`. Clients obtain the scoped
connection from `local_db`. Never nest the transaction context or hold it open during model inference.
Publish scratchpad confirmations through `after_commit`. Chroma and SQLite have separate commit
boundaries, so use stable IDs and verification for cross-store operations.

## Public contracts

| Contract | Consumer responsibility |
| --- | --- |
| `VectorDBClient` | Use bulk reads, metadata patching and batch deletion. Only `chroma_client.py` accesses the Chroma collection. |
| `CompletionClient` | Pass the role and timeout. The llama.cpp adapter returns content, tool calls, finish reason and usage. It raises typed errors with retryability. |
| `CompletionProvider` and `ToolExecutor` | Supply the agent loop with chat and tool callbacks. The loop owns the bounded iteration policy. |
| `ExecutionPolicy` | Implement execution and reconciliation for a persistent action. Register its policy in `tool_catalog.py`. |
| `JobHandler` | Consume the payload and job ID. Raise on failure so the worker retains the job for retry. |

The scheduler serializes access to each model server. When the background model is unconfigured,
background calls use the main endpoint, model and lock. Domain modules own prompts and output validation.

## Naming and tests

Keep the existing package names. Use snake_case for modules, descriptive verbs for operations
and `is_` or `has_` for predicates. Use `_service` for coordination, `_policy` for decisions,
`_store` for memory access, `_worker` for job consumers and `_lifecycle` for maintenance.
Prefer a module API for a single implementation. Add a protocol where there is a real substitution point.

Put tests under `tests/<domain>/test_<responsibility>.py`. Run `python -m pytest -q -p no:cacheprovider`
from the project root. [Boundary checks](../tests/architecture/test_boundaries.py) cover schema
registration, client ownership, SQL placement, vector internals and the current persistent tool policies.
When adding a new persistent tool, include its expected policy in the test and simulate interrupted execution.
