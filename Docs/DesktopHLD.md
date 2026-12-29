# SEVEN desktop high-level design

This document defines how the native desktop and the Python assistant should evolve together. For build commands, the live wire format and troubleshooting, see [Desktop architecture](DesktopArchitecture.md).

## 1. Scope and requirements

A user launches one desktop application, waits for local models and memory to become available, and can continue a conversation while the interface stays responsive. Future views should explain what the assistant did, what it remembered and which actions need approval.

| Status | Meaning | Scope |
|---|---|---|
| Implemented | Present in the current source | Windows splash, session startup, Markdown chat, compact companion, progress events, tool receipts and activity controls, one outstanding turn, shutdown on pipe closure |
| Implemented | Optional local voice | Hindi and English phrase dictation, input meter and interruptible spoken replies |
| Planned | Intended product capability | Agent token streaming, conversation history, permission prompts, memory review and graph exploration |
| Proposed | Engineering choice awaiting validation | JSON-RPC 2.0, module layout, performance budgets and distribution strategy |

The CLI stays available. Both entry points use the same Python services. A desktop session and a CLI session cannot concurrently own the same SQLite directory.

## 2. System architecture

```mermaid
flowchart TB
    subgraph Rust["Desktop process · Rust"]
        Views["Splash and chat"]
        Future["Planned views · memory, tools, graph, settings"]
        State["View state and commands"]
        Bridge["Process supervisor and pipe I/O"]
        Views <--> State
        Future -.-> State
        State <--> Bridge
    end
    subgraph Python["Backend process · Python"]
        Adapter["Desktop adapter"]
        Runtime["Application lifecycle and session ownership"]
        Agent["AgentTurnService"]
        Memory["Memory and knowledge graph"]
        Tools["Tool validation and execution"]
        Jobs["Durable workers"]
        Adapter --> Runtime --> Agent
        Agent --> Memory
        Agent --> Tools
        Agent --> Jobs
        Jobs --> Memory
    end
    Bridge <-->|Private stdin and stdout| Adapter
    Bridge <-->|Separate voice pipe| Voice["Optional Python voice worker"]
    Voice <--> Audio["Default microphone and speakers"]
    CLI["Alternative CLI entry"] --> Runtime
    Agent --> Models["Local llama.cpp servers"]
    Jobs --> Models
    Memory --> Vectors[("ChromaDB")]
    Memory --> SQL[("SQLite")]
    Jobs --> SQL
    Agent --> SQL
```

The desktop launches one Python assistant session. Both chat layouts share it. A separate [voice worker](VoiceArchitecture.md) starts on demand and owns audio devices and speech models. Only the assistant session owns the memory stores. Neither pipe requires an HTTP listener. Python still uses local model servers.

## 3. Technology choices

| Layer | Current choice | Rationale and trade-off |
|---|---|---|
| Presentation | Rust, GPUI Kit 1.1.0 and SVG | Native GPU rendering and custom drawing. Windows builds require a Rust and C++ toolchain. |
| Concurrency | GPUI tasks, OS threads and async-channel | Keep blocking pipe reads and writes off the render thread. Evaluate Tokio only if additional asynchronous work justifies it. |
| Serialization | serde_json and Python json | Line framing is easy to inspect. Concurrent operations require identifiers. |
| Application | Python and AgentTurnService | Reuse existing model, memory, tool and recovery policies across interfaces. |
| Persistence | SQLite and ChromaDB | Python coordinates relational and vector writes. Recovery must account for independent stores. |

## 4. Frontend boundaries

The shell owns window lifetime and navigation. A view owns ephemeral state such as scroll position, draft text and selection. The session connection owns transport state. Python owns authoritative turn outcomes. A rendered transcript is a view of a session, never the source of truth for successful actions.

Planned navigation starts with Chat, Memory, Tools and Settings. A command palette can route to the same actions as buttons. A floating window must reuse the existing connection. A hidden view should release animation and rendering work while session events continue.

## 5. Backend boundaries

- The runtime acquires exclusive ownership, initializes storage and models, recovers interrupted work and starts workers.
- The desktop adapter translates messages. The turn service assembles context, invokes inference, handles tool execution and records outcomes.
- Memory services resolve current versions, evidence and review decisions. Workers process extraction and consolidation independently of the visible chat.
- New interfaces should call application services for history, memory and tool operations. Database paths, SQL, tool dispatch and model credentials stay outside view logic.

## 6. IPC contract and evolution

The [current protocol](DesktopArchitecture.md#wire-format) supports one question and one final response at a time. The following **proposed** JSON-RPC 2.0 exchange illustrates the next design. These frames cannot be sent to the current adapter.

```json
{"jsonrpc":"2.0","id":"r7","method":"chat.send","params":{"clientTurnId":"t7","text":"Hello"}}
{"jsonrpc":"2.0","method":"chat.delta","params":{"clientTurnId":"t7","seq":1,"text":"Hi"}}
{"jsonrpc":"2.0","id":"r7","result":{"turnId":"s42","status":"completed","text":"Hi"}}
```

- Negotiate a protocol version and capabilities before accepting commands. Reject incompatible peers with an actionable error. Upgrade both bundled endpoints together.
- Bind the session to the connection. Use request IDs for replies and client turn IDs for deduplication. Order deltas by sequence. Replace provisional text with the authoritative final response.
- Bound frame sizes and queue lengths. Coalesce text updates when rendering falls behind. Preserve terminal events and permission decisions.
- Return structured errors for invalid inputs, busy sessions and unavailable services. A cancellation request needs an acknowledged outcome, including any actions already performed.
- Keep the adapter responsive to cancellation and approvals while a turn runs. Serialize turn execution per session. The current synchronous read loop needs to change before introducing such controls.

## 7. Lifecycle and data flows

```mermaid
sequenceDiagram
    participant U as Desktop
    participant P as Python runtime
    participant A as Turn service
    participant M as Memory and storage
    participant T as Tools
    U->>P: Launch child and display splash
    P->>M: Initialize, check collections and recover
    P->>P: Check models and bind session
    P-->>U: Ready
    U->>A: Submit through adapter
    A->>M: Record turn and retrieve relevant context
    A->>A: Run inference
    opt Tool requested
        A->>T: Validate and dispatch under policy
        T-->>A: Execution outcome
    end
    A->>M: Record outcome and eligible work
    A-->>U: Final reply through adapter
    P->>M: Workers process eligible jobs
    U->>P: Close pipe
    P->>P: Flush session, stop services and release ownership
```

**Planned approval flow.** Python pauses a specific operation and emits a request with a single-use ID, validated arguments and scope. The UI displays the proposed effect. Python verifies the decision against that operation before dispatch. Timeout or disconnect denies the pending action.

**Planned memory review.** Fetch a bounded page of active memories. Load version history on selection. Submit corrections with the expected current version. If it changed, refresh before applying a decision. The UI must never edit supersession links directly.

## 8. Proposed project structure

Split modules as their responsibilities grow. Existing paths are mapped in the [implementation guide](DesktopArchitecture.md#source-map).

```text
Desktop/
  Cargo.toml, Cargo.lock, assets/
  src/
    main.rs          process entry
    app.rs           window and session coordination
    views/           splash, chat, memory, tools, settings
    components/      composer, transcript, approval cards
    theme/           typography, colours, spacing
    animations/      orbit and transitions
    state/           presentation state and reducers
    services/        typed desktop operations
    ipc/             child process, framing and events
Interfaces/desktop/  proposed Python adapter split
  server.py          transport and dispatch
  handlers.py        application service calls
  events.py          progress and notifications
  schemas.py         protocol validation
Runtime/             lifecycle and readiness
LLMEngine/           turns, inference and workers
MemoryManagement/    memory lifecycle and retrieval
ToolCalling/         policy and execution
KnowledgeGraph/      graph processing
Database/            persistence and recovery
```

Views depend on typed operations. Transport code should remain independent of widgets. A future adapter split can retain `Runtime.desktop` as the launch entry point.

## 9. Visual design and accessibility

The stationary orange Return mark anchors the charcoal splash. The animated light resolves into the complete logo. Chat keeps the message composer accessible while the transcript scrolls. Use orange for primary actions, neutral text for conversation and explicit labels for status.

Planned shared tokens cover background, surface, accent, text, spacing, type scale and focus indicators. Validate keyboard navigation, high DPI, reduced motion, screen-reader labels and contrast. Evaluate Inter, Geist and Lucide before bundling fonts or icons.

## 10. Performance and resource management

Proposed targets apply to the Rust process alone. Measure Python, model servers and total system usage separately.

| Metric | Initial target | Measurement |
|---|---|---|
| Launch to first paint | Under 1 second | Timestamp process launch and first presented frame |
| Idle chat | Under 1% CPU and 100 MB private working set | Average over 60 seconds after readiness |
| Active animation | 60 frames per second on a 60 Hz display | Record frame intervals during simultaneous model loading |
| Hidden window | No continuous animation requests | Trace frame scheduling while minimized |

Record cold and warm backend readiness separately. Never dismiss the splash on a timer. Profile long transcripts before introducing virtualization. Page history and memory results, defer graph loading and cap buffered streaming data.

## 11. Security and privacy

Private pipes reduce exposure but the child process runs with user privileges. Treat model output and tool parameters as untrusted. Validate requests and enforce permissions in Python. Keep secrets out of IPC errors and review logging before sharing diagnostics. Use temporary stores for automated tests. Markdown rendering blocks remote images and limits external link activation to user clicks on HTTP(S) links.

## 12. Recovery and failure policy

| Failure | Current behavior | Planned improvement |
|---|---|---|
| Required service unavailable | Startup fails or waits for backend checks | Identify failing stage and offer bounded retry |
| Child exits during chat | Session ends | Reconcile pending turn by ID before offering retry |
| Malformed reply or hung process | A turn may remain pending | Deadline, protocol error and explicit recovery action |
| Close during inference | EOF observed after synchronous work returns | Cooperative cancellation and bounded shutdown |
| Interrupted memory write | Python recovery handles journaled work | Expose recovery status without automatic destructive repair |

Never silently replay an ambiguous tool action. Check the stored turn and execution receipt first.

## 13. Verification strategy

Use unit tests for message parsing, pending state and readiness. Add contract fixtures shared by Rust and Python for Unicode, multi-line text, malformed frames and disconnects. Run an isolated live test covering two related turns, a failed operation, window closure and restart. Test reduced motion and multiple display scales. Gate streaming on event ordering, cancellation and duplicate delivery tests.

## 14. Build and distribution

The current executable relies on the source checkout and its Python environment. A distributable build needs relocatable runtime discovery, pinned dependencies, a model setup flow, writable per-user data paths, license review and clean-machine testing. Verify upgrades with backed-up SQLite and Chroma stores. Test rollback against compatible data before publishing a signed installer.

## 15. Roadmap

| Phase | Deliverable | Exit criterion |
|---|---|---|
| 0 | Native feasibility | Windows build and measured resource baseline |
| 1 | Shell and design system | Keyboard-accessible navigation, themes and window lifecycle |
| 2 | IPC and lifecycle | Version negotiation, typed errors and disconnect tests |
| 3 | Chat | Streaming, Markdown, code blocks and restored history |
| 4 | Tool activity | Verified receipts, permissions and denial handling |
| 5 | Memory explorer | Search, version history and conflict-aware review |
| 6 | Graph and diagnostics | Bounded exploration and worker status |
| 7 | Quick access | Tray, shortcuts and floating window share one runtime |
| 8 | Distribution | Performance gates, installer and upgrade tests |

Basic shell, IPC and chat capabilities already exist. Phase numbers organize the remaining work and do not indicate completion.

## 16. Architectural decisions

| Decision | Status | Consequence |
|---|---|---|
| Native Rust presentation with Python execution | Adopted | Two toolchains, one implementation of agent behavior |
| Parent-owned child with private pipes | Adopted | No desktop server port. The session follows the desktop lifetime. |
| One owner per SQLite directory | Adopted | Independent clients cannot safely share live state. |
| Correlated JSON-RPC messages | Proposed | Enables streaming and approvals but requires a coordinated migration. |

## 17. Extension points

Dictation appends text to the shared composer. The user reviews and submits it through the same command as typed chat. Tool extensions should register with Python policies and expose display metadata to Rust. A future multi-client service would require a separate decision covering authentication, ownership and reconnection.
