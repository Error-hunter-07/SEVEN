# SEVEN session flow

Run `python -m LLMEngine.cli`. The [application context](../Runtime/application.py)
owns startup and shutdown. Importing the CLI or the chat client does not launch servers or workers.
Use one session per running CLI. History and scratchpad state are still shared within a process.

## 1. Application startup

[Earlier session sequence diagram](SessionLifecycleDiagram.svg)

```text
CLI enters application()
  -> Configure logging and initialize SQLite
  -> Start Chroma initialization
  -> Bootstrap chat and optional background models
  -> Attach the semantic store when both vector collections are ready
  -> Start extraction, chunk and reflection consumers
  -> Wait up to five seconds for outstanding chunks
  -> Run session startup
  -> Start working and episodic maintenance
  -> Yield AgentTurnService
```

## 2. Session start

The recovery sweep runs before registering the new session. An older session with
outstanding chunks keeps its snapshot until a later sweep. Semantic decay runs once
the vector backend is attached.

## 3. A single turn

1. `AgentTurnService.ask` creates an agent turn ID and begins the scratchpad task.
2. The prompt builder retrieves context. The agent loop receives the current request
   separately from retrieved memory. The token manager budgets each request.
3. `llm_client.request_completion` supplies available tools. Persistent tool calls
   use the [execution journal](ToolArchitecture.md). The first decision is limited
   to planning tools. The loop permits up to five tool batches and a final synthesis.
4. The service appends plain protocol messages to history. It records the completed
   question and answer with the session counter and saves the full conversation snapshot.
5. The CLI formats the returned text for display. Use `/resume` or `/resume <turn_id>`
   to check interrupted writes and synthesize a response with tools disabled.

## 4. Background workers during a turn

| Worker | Trigger | Durable effect |
| --- | --- | --- |
| Semantic extraction | Each eligible turn extends a session batch. The fifth releases it. | Extracted facts go through the semantic promotion and comparison policies. |
| Chunk summary | Every five turns and any partial batch on exit | The covered range and summary commit with a replay receipt. |
| Reflection | A completed full chunk or eligible session end | Stable IDs protect working-memory directives on replay. |

The workers share leases, renewal, backoff and acknowledgement. Startup and shutdown
release partial semantic batches. The episodic accumulator is in memory, while completed
turns are also available in `session_turns`.

## 5. Clean session end

`/stop`, end of input and interruption all exit the application context. The shutdown
sequence flushes extraction and pending chunks, runs session finalization, drains
reflections and stops the model processes. If chunks remain, the backup stays available.

For sessions with sufficient activity, finalization records the episode request before
writing to Chroma. It uses a stable session-derived episode ID. The graph queue entry,
session cleanup and finalization record removal share a SQLite transaction. Reflection
consolidation reviews working-memory directives. Task goals and errors remain session context.

## 6. Crash recovery

```text
Recoverable session
  -> Resume any existing finalization request
  -> Otherwise reconstruct completed ranges and uncovered turns in order
  -> Use the raw conversation for legacy snapshots where necessary
  -> Generate an interrupted episode
  -> Persist the episode and complete the graph handoff
```

If storage or graph handoff fails, the session stays available for retry.
The graph reads the specific queued episode ID even after archival.

## 7. The /sleep command

The Knowledge Graph sleep pipeline is triggered manually by the user typing `/sleep`:

```
User types /sleep [N]
  ↓
cli.py → _handle_sleep(arg)
  ↓
sleep_scheduler.run_sleep_cycle(max_batches=N)
  ↓
┌─ For each pending session (up to N) ───────────────────────────┐
│                                                                │
│  memory_selector.get_next_batch()                              │
│    → kg_sleep_queue WHERE processed_at IS NULL                 │
│    → hydrate with ChromaDB texts (episode + semantic)          │
│                                                                │
│  entity_extractor.extract_entities_from_bundle(bundle)         │
│    → ONE background LLM call → entities + candidate relations  │
│                                                                │
│  entity_resolver.resolve_entities(extraction)                  │
│    → cascade: exact name → alias → keyword → create new        │
│                                                                │
│  subgraph_retriever.fetch_subgraph(resolved)                   │
│    → BFS from resolved nodes (1 hop, 15 nodes max)             │
│                                                                │
│  operation_proposer.propose_operations(resolved, subgraph)     │
│    → ONE background LLM call → minimum graph operations        │
│                                                                │
│  validator.validate_operations(proposed)                       │
│    → deterministic checks (node exists, no duplicate, etc.)    │
│                                                                │
│  _execute_valid_ops(validation_results)                        │
│    → insert edges, update confidence, deactivate, add aliases  │
│                                                                │
│  _link_memories_to_nodes(resolved, bundle)                     │
│    → kg_memory_nodes (links ChromaDB IDs → graph nodes)        │
│                                                                │
│  mark_processed(session_id)                                    │
│    → stamps queue row (not deleted, just timestamped)          │
│                                                                │
└────────────────────────────────────────────────────────────────┘
  ↓
Print SleepReport summary
```

Each session goes through the full pipeline independently. If any step fails, the session stays pending for the next `/sleep`. The scheduler allows up to three retries after the first attempt. Graph writes and queue acknowledgement commit together.


---

## 8. History and context limits

`history_manager.py` keeps the current in-memory history and selects recent turns for
the model. `PromptBuilder/token_manager.py` limits the request to the smaller of
32,000 tokens and the configured chat context, with space reserved for the response
and a safety margin. Agent iterations leave more room for tool output.

See [architecture and contribution guide](Architecture.md) for module ownership.
