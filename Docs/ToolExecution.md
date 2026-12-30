# Execution lifecycle

Native and tagged calls share the same dispatch gate. Phase selection, schema validation and permission checks precede execution. A normalized call executes once per batch. Tool results include execution ID and elapsed milliseconds for actual invocations. Existing records remain readable through optional defaults.

For journaled desktop actions, the existing turn journal identifies requests by a digest of normalized arguments, avoiding a second plaintext copy of clipboard writes or URLs in the journal. Chat messages and tool results still follow the ordinary session retention policy. Duplicate confirmed calls reuse receipts. Interrupted running actions reconcile to unknown and are never automatically repeated. Read-only clipboard results are not journaled as desktop writes.

Deadlines are cooperative. A handler can check the current context between operations. They do not terminate blocked native code. The dispatcher distinguishes timeouts and cancellation from confirmed success. Keep OS actions serial and use bounded OS waits where available.

## Turn limits and recovery

A turn starts with 20 calls shared across model dispatch, routines and briefing lookups, and up to 20 model rounds. When either limit is reached, Continue adds 20 calls and rounds for this turn only. Stop, expiry or disconnection ends tool execution. A final text-only answer can summarize completed work. Duplicate-loop protection and per-tool consent remain independent. A repeated refusal for the same normalized operation and target returns immediately. Nested requests inherit cancellation and cannot extend their parent deadline. Waiting for nested approval consumes the remaining parent time.

A routine step is identified by the turn, routine ID, step index and normalized action. Two identical intentional steps execute independently. A replay reuses the existing receipt. Routine read data and pytest output are returned transiently and omitted from durable execution results. Chat history has its own retention policy.

Deleted notes keep an empty reserved row to prevent future ID reuse without renumbering existing records. The delete prompt shows a preview and the write compares the original contents. For older items, pass the lowest visible ID as before_id to list_items.

Provider sockets have timeouts. A bounded worker pool also limits the time the caller waits for page and transcript retrieval. A timed-out read may finish in a background thread, but cannot append late source cards. A timed-out external process can have partial effects. Check before retrying.
