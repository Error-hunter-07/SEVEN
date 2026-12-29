# Execution lifecycle

Native and tagged calls share the same dispatch gate. Phase selection, schema validation and permission checks precede execution. A normalized call executes once per batch. Tool results include execution ID and elapsed milliseconds for actual invocations. Existing records remain readable through optional defaults.

For journaled desktop actions, the existing turn journal identifies requests by a digest of normalized arguments, avoiding a second plaintext copy of clipboard writes or URLs in the journal. Chat messages and tool results still follow the ordinary session retention policy. Duplicate confirmed calls reuse receipts. Interrupted running actions reconcile to unknown and are never automatically repeated. Read-only clipboard results are not journaled as desktop writes.

Deadlines are cooperative. A handler can check the current context between operations. They do not terminate blocked native code. The dispatcher distinguishes timeouts and cancellation from confirmed success. Keep OS actions serial and use bounded OS waits where available.
