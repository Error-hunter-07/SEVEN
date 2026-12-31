# SEVEN session flow

![Startup sequence](StartupSequence.png)

## Startup

Run `python -m LLMEngine.cli`. The application context configures logging, initializes SQLite, starts Chroma initialization and boots the main model. A configured background server completes its readiness check before workers start. When Chroma is ready, the semantic backend is attached and maintenance starts. The extraction, chunk and reflection consumers start before the recovery sweep. Startup briefly waits for pending chunks, then registers the current session.

## Session lifecycle

![Session lifecycle](SessionLifecycle.png)

The CLI owns the interactive session. Each request enters `AgentTurnService.ask`, creates a durable turn record and resets the task scratchpad. The prompt builder retrieves relevant evidence. The bounded agent loop requests a completion, executes authorized tools when needed and returns a response. Completed turns and eligible extraction batches are persisted in SQLite. The full conversation snapshot is also saved.

![Agent execution and prompt assembly](AgentExecutionAndPromptAssembly.png)

The first model decision is restricted to planning tools. Each turn starts with 20 tool rounds and 20 calls including nested steps. Extending either limit requires one-time consent. The repetition guard remains separate. Retrieved evidence is separately labeled in the model request. A tools-disabled synthesis can report progress when the iteration limit is reached. Interrupted persistent actions can be inspected through `/resume` or `/resume <turn_id>`.

## Background jobs

![Background jobs and recovery](BackgroundJobsAndRecovery.png)

| Job | Trigger | Persistence |
| --- | --- | --- |
| Extraction | Each eligible turn extends a batch; five turns or a flush releases it | Saved facts and stable memory IDs support replay |
| Chunk summary | Five-turn boundary or partial shutdown flush | Summary range and receipt commit together |
| Reflection | Completed chunk or session-end request | Scoped directives are stored in working memory |

Workers claim renewable SQLite leases. Failures receive backoff and eventually enter the dead-letter state with their payload retained. An explicit requeue can return a dead-letter job to pending. Shutdown waits for work within configured timeouts; unfinished durable jobs remain available for replay.

## Clean shutdown

`/stop`, end of input and interruption exit the application context. It flushes extraction and pending chunks, runs session finalization, waits for reflection work and stops model processes. Finalization writes an episode when the session has meaningful activity. The graph queue handoff and session closure share a transaction. Failed finalization retains recovery data.

## Crash recovery

![Crash recovery](CrashRecovery.png)

Startup inspects stale in-progress sessions. A session with pending chunk work is deferred. Otherwise recovery resumes an existing finalization or reconstructs the timeline from covered chunk ranges and uncovered turns. A failed episode write or graph handoff leaves the backup available. Deferred recovery can wait until a later startup.

## Manual graph processing

The `/sleep` command processes pending graph sessions. Each session is hydrated, extracted, resolved against the global graph and validated before writes and acknowledgement commit. A failed session remains pending while the current cycle attempts other sessions. See the [knowledge graph diagram](KnowledgeGraph.png) and [query diagram](KnowledgeGraphQuery.png).

## Context limits

The history manager retains recent user turns with their tool messages. The token manager caps the configured context at 32,000 tokens before response and safety reserves. Optional evidence and older history are trimmed to fit. Counts use the configured local token-counting helper and remain estimates of model-template usage.

See [memory architecture](MemoryArchitecture.md) and [tool architecture](ToolArchitecture.md).


## Phase 1 service contract

Each service instance owns its conversation, scratchpad and turn lock.
Use `ask_result()` for structured outcomes, action receipts, persistence status,
warnings and completion reason. The CLI uses `ask()` for text. Session-scoped
resume is the default for the service. The single-owner CLI can explicitly
inspect interrupted writes from earlier sessions.

Model calls happen outside the turn transaction. The journal transition,
completed turn, conversation snapshot, eligible extraction and any five-turn
chunk intent commit together. A database failure leaves the response marked
unsaved. Failed answers and partial turns do not queue automatic extraction.
A completed action can still be reconciled when its answer was interrupted.
