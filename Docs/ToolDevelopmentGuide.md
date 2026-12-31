# Adding a SEVEN tool

Read this alongside [permissions](ToolPermissions.md), [routing](ToolOrchestration.md), [execution](ToolExecution.md) and the [domain guide](ToolDomains.md). The [optional tool catalog](ToolExtensions.md) covers 75 extensions in addition to 39 base registrations. Wikipedia has a separate opt-in. Use the original 10 memory tools as compatibility references.

## Trace one turn

```mermaid
sequenceDiagram
    participant UI as CLI / GPUI
    participant Agent as AgentTurnService
    participant Select as Selector
    participant Model as Local model
    participant Gate as Executor
    participant Policy as Execution policy
    UI->>Agent: User message
    Agent->>Select: Query and previous user context
    Select-->>Agent: Allowed task names
    Agent->>Model: Planning schema, then selected schemas
    Model-->>Gate: Native call or tagged JSON through agent loop
    Gate->>Gate: Check phase, normalize, validate, assess capability
    opt Approval required
        Gate->>UI: Nonce and exact target
        UI-->>Gate: Deny or scoped grant
    end
    alt Denied
        Gate-->>Agent: DENIED without calling handler
    else Authorized
        Gate->>Policy: Dispatch with turn and bounded context
        Policy-->>Agent: Structured result or verified prior receipt
    end
    Agent->>Model: Result evidence and next decision
    Agent-->>UI: Progress, receipts and final answer
```

1. Trace “Calculate 714 * 93” through [the agent service](../LLMEngine/agent_turn_service.py), [selector](../ToolCalling/selector.py), [loop](../LLMEngine/agent_loop.py) and [executor](../ToolCalling/tool_executor.py). The restricted planning step comes first. The calculation handler accepts only a small arithmetic grammar and returns 66402.
2. Compare “Set volume to 25” with “Set volume to 125”. The second fails validation before showing a prompt. The first requires approval unless an exact grant exists. Denial produces a blocked receipt. A different percentage requires a new grant.
3. Trace “Create a task” through [the personal items client](../Database/personal_items_db_client.py). A repeated identical write in the same turn uses the prior receipt. A separate turn is a new request.
4. Run [integration tests](../tests/tools/test_tool_walkthrough.py) for concrete examples. See [the IPC test](../tests/tools/test_approval_ipc.py) for a simulated desktop approval and denial during a live turn.

## Implementation checklist

- Create a small typed handler under Tools. Use explicit primitive arguments. Keep paths, executable names and network endpoints constrained by the adapter.
- Register a reviewed capability in ToolCalling/permissions.py. Prefer one-time approval for private data and irreversible effects. Never add a saved-grant exception just to simplify tests.
- Register the callable in the relevant catalog. Include a unique name, description, exact argument keys, domain, capability and English/Hindi discovery phrases. Add target validation before authorization. Do not put results or model-provided text into policy decisions.
- Select a transaction policy for database writes or ExternalAction for operating-system effects. Return ToolResult with an honest status. Use the current execution context for cooperative checkpoints in long operations.
- Test normalized native and tagged input, routing, denied calls, invalid targets, unavailability, duplicates and interrupted execution. Use fake adapters for external effects. Add a walkthrough to the domain guide.
- Run the Python suite, dependency checks and desktop build from the repository root.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
.\.venv\Scripts\python.exe -m pip check
.\Desktop\build.ps1
```

## Verification boundaries

The development run passed 157 tests. The local model exercised arithmetic and timezone selection with an isolated scratchpad. Read-only Windows hardware, battery, storage and volume checks succeeded. The suite uses simulated OS writes, notification delivery and network responses. Visually verify approvals in both window modes and test real OS actions on a consenting test desktop before release.

Semantic retrieval for tool selection and parallel actions remain future options. Current selection is deterministic and execution is serial. There is no general-purpose command runner. The new personal_items table is additive. Back up the local data directory before a production upgrade.
