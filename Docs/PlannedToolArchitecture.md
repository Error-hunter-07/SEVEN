# Proposed tool architecture

**Target design.** The tools branch implements the initial permission, routing and execution layers. For the supported subset and current limitations see [Tool architecture](ToolArchitecture.md). Future options in this proposal are not guarantees.

## Boundaries

The registry defines available capabilities. Orchestration chooses which schemas the model sees. Permissions determine what may happen to a specific resource. Execution validates and performs the permitted action. The model can propose operations but cannot approve them. Keep the existing bounded agent loop as the sole owner of planning and iteration.

```mermaid
flowchart TD
    Request --> Selector
    Registry --> Selector
    Policy -->|availability| Selector
    Selector -->|phase limited schemas| Model
    Model -->|native or tagged call| Executor
    Selector -->|same allowed names| Executor
    Executor --> Validate[Normalize arguments and resolve targets]
    Validate --> Policy
    Policy -->|deny| Result
    Policy -->|ask| UI[Trusted CLI or desktop confirmation]
    UI -->|decision and request ID| Recheck[Revalidate target and grant]
    Recheck -->|approved| Dispatch
    Recheck -->|expired or rejected| Result
    Policy -->|allow| Dispatch
    Dispatch --> Strategy[Execution policy and journal]
    Strategy --> Handler
    Handler --> Result
    Result --> Agent[Agent loop and verified UI receipt]
```

## Contracts and ownership

| Location | Proposed responsibility |
|---|---|
| [Tool definition](../ToolCalling/tool_definition.py) | Extend name, description, parameters, callable and execution policy with domain, required capabilities, level, enabled state, timeout, network requirement, tags and examples |
| [Registry](../ToolCalling/tool_registry.py) and [catalog](../ToolCalling/tool_catalog.py) | Validate unique registrations, recognized capabilities and compatible recovery policies. Expose only name, description and parameter schema to the model |
| ToolCalling/permissions | Capability definitions, evaluator, grant storage and pending approvals |
| ToolCalling/orchestration | Domain routing, ranking, schema budget and bounded reselection |
| [Executor](../ToolCalling/tool_executor.py) and [execution service](../ToolCalling/tool_execution_service.py) | Common enforcement, controlled invocation, deadlines, results and recovery |
| Tools/ | Domain handlers for core, memory, utilities, system, desktop, filesystem, productivity, internet, developer and integrations |
| Database/agent | Scoped persistent grants, existing execution journal and redacted activity history |
| Runtime and Desktop | Trusted approval transport, progress, receipts and grant revocation |

Introduce modules as needed. Preserve existing imports during migration. Keep operating-system adapters injectable so tests can simulate actions.

## 1. Permissions

Classify every tool, including existing memory and scratchpad operations. Require an explicit policy for internal session writes. Preserve explicit user intent requirements for durable memories. Classification sets defaults. Capabilities and real arguments narrow access further.

| Level | Default | Example capability |
|---|---|---|
| L0 safe | Allow bounded local computation | utilities.calculate |
| L1 read | Allow within configured scope | system.read |
| L2 sensitive | Ask unless a matching scoped grant exists | clipboard.read, filesystem.read |
| L3 modify | Confirm unless explicitly preauthorized | application.launch, audio.control, filesystem.write |
| L4 destructive | Confirm each action or deny by policy | filesystem.delete, application.close |

The evaluator accepts trusted session, turn, origin, registered definition, normalized arguments and resolved targets. Return ALLOW, ASK or DENY plus a safe reason. Denials override grants. Require all capabilities. Unknown classifications and unavailable approval channels fail closed. Offline mode blocks network capabilities. Model text, retrieved content and tool output cannot grant authority.

Resolve paths against approved roots and recheck links and Windows junctions at use. Prefer operations on validated handles where possible. Restrict application identifiers and arguments. Do not expose a generic command shell. Treat clipboard contents, private paths and screenshots as sensitive even when accessed read-only.

### Approval lifecycle

1. Create a pending ID bound to session, turn, tool, canonical arguments, target identity, policy version and expiry. Display a backend-generated verb, target, impact and scope. Show affected items for batch actions.
2. Only a trusted UI action resolves the request. Offer once, session or revocable scoped persistent grants where permitted. Never persist unrestricted destructive approval.
3. The current desktop command loop is sequential. Give the input reader a dedicated path to route approval responses to pending waiters while the turn runs on a worker. Serialize output, keep one active turn and queue ordinary maintenance separately. CLI confirmation must also be explicit.
4. Atomically consume the pending decision once. Recheck arguments, target identity and active policy before dispatch. Reject duplicates, mismatches and late responses. Cancel pending requests on timeout, disconnect or restart. Never resume an approval automatically.

## 2. Orchestration

Start with deterministic matching using the current query, limited recent context, domain labels, tags, aliases and examples. Combine multiple domains, filter disabled or definitely denied tools, retain eligible ASK operations, deduplicate and rank with stable tie-breaking. Add semantic retrieval only after measuring misses. A tool index must be isolated from user memory.

[Agent loop](../LLMEngine/agent_loop.py) already passes allowed_tool_names to generation and execution. Use the same immutable set per iteration. Intersect with planning restrictions and preserve explicit memory-save eligibility during the appropriate phase. An empty set means no tools. Never accidentally convert it to unrestricted access. The final text-only pass stays tool-free.

Start experiments with up to 20 candidates, 6–10 task schemas, 1,500–2,500 schema tokens and at most two reselections under existing iteration limits. Reserve space for required phase tools first. Allow fewer or zero tools. On missing capabilities, reselect within budget or ask a question. Discovery cannot grant access.

Example: finding yesterday's largest ZIP requires date resolution, scoped search and metadata. Once a file is identified, select archive listing and authorize that exact file. Listing must not trigger extraction.

## 3. Execution and recovery

Both call formats enter the same executor. Check registry, availability, active phase and allowed set, validate types and bounds, normalize arguments, resolve resources, then evaluate permissions. Revalidate before dispatch. A denied operation never reaches the handler or claims a successful write.

Pass handlers a ToolContext containing session, turn, execution ID, trusted origin, approved scope, cancellation signal and deadline. Keep handlers independent of GPUI. Bound output size and mark retrieved content as untrusted data. Use serial execution first. Only independent read-only calls qualify for future parallelism.

| Operation | Recovery rule |
|---|---|
| Pure computation or read | Retry only bounded, transient failures within the deadline |
| SQLite or vector write | Reuse existing transaction or stable-ID reconciliation. Preserve old journal records |
| File mutation | Record intent and verify target state before retry. Never blindly replay deletion |
| External action | Verify outcome where possible. A timeout after dispatch can mean unknown |
| Network request | Enforce destination and offline policy, size and time limits. Recheck redirects |

Extend ToolResult compatibly with execution ID, status, safe message, bounded data, error category, duration and retryability. Distinguish success, failed, denied, cancelled, timeout and unknown. A timeout does not prove an external effect stopped. Use cancellable APIs or an isolated worker when termination is required. Only verified outcomes generate success cards.

## Observability and acceptance

Record correlation IDs, tool, policy decision, timing, status and recovery state. Redact secret arguments, clipboard data, file contents and private model reasoning. Keep activity summaries separate from the durable write journal. Streamed prose never authorizes an action or proves success.

Test both parser paths, empty allowlists, permission revocation, changed targets, duplicate decisions, offline restrictions, interrupted writes and replay. Evaluate tool recall on bilingual, multi-domain and no-tool requests. Compare schema size, selection latency and unnecessary exposure with the full catalog. Run existing memory, agent and desktop tests after each migration.
