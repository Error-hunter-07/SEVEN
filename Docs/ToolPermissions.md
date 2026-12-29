# Tool access

Every registered tool has a domain and a reviewed capability. The executor checks phase selection, validates arguments and evaluates the capability before dispatch. Internal scratchpad operations and memory recall retain session access. Durable saves retain their existing write policy. L0 computation and L1 reads can run automatically. Sensitive access, modifications and destructive operations require a trusted approval channel and recorded turn. Missing authorization fails closed.

## Interactive approval

The desktop Tools panel offers **Reset tool permissions**. It also shows the last eight recent invocations or authorization denials with status and available execution timings. This list is process-local. It excludes raw arguments and results. Normal conversation history and persistent operation receipts have separate retention rules.

CLI and desktop present the normalized target for up to 60 seconds. Only a matching desktop request ID can resolve a prompt. One-time access is the default. App launches, known folders and audio controls can also be remembered for the session or persisted for the exact arguments in ~/.seven/tool-grants.json. Type /permissions reset in either chat to clear this session and saved grants. Other running sessions retain their own in-memory decisions. Clipboard and URL requests always require confirmation.
