# Tool access

Every registered tool has a domain and a reviewed capability. The executor checks phase selection, validates arguments and evaluates the capability before dispatch. Internal scratchpad operations and memory recall retain session access. Durable saves retain their existing write policy. L0 computation and L1 reads can run automatically. Sensitive access, modifications and destructive operations require a trusted approval channel and recorded turn. Missing authorization fails closed.

## Interactive approval

When a tool requires approval, SEVEN opens a floating native window and retains the same controls in the chat. Closing the popup leaves the chat controls available. Choose Deny, Allow once, or (for reusable targets) This session or Always. Both views refer to one request. Ignoring the request for 60 seconds leaves the action unexecuted and reports expiry. A disconnected approval channel also blocks the action.

An explicit command such as “set system volume to 50%” goes directly through the normal selector, validation, permission and receipt checks without waiting for model planning. A matching saved grant can skip the prompt. Reset permissions to test the prompt again.

The desktop Tools panel offers **Reset tool permissions**. It also shows the last eight recent invocations or authorization denials with status and available execution timings. This list is process-local. It excludes raw arguments and results. Normal conversation history and persistent operation receipts have separate retention rules.

CLI and desktop present the normalized target for up to 60 seconds. Only a matching desktop request ID can resolve a prompt. One-time access is the default. App launches, known folders and audio controls can also be remembered for the session or persisted for the exact arguments in ~/.seven/tool-grants.json. Type /permissions reset in either chat to clear this session and saved grants. Other running sessions retain their own in-memory decisions. Clipboard and URL requests always require confirmation.

## Managing access

Open **Permissions** in chat or enter `/permissions`. The CLI lists grants for the same command. Review the exact target and scope, revoke a single grant in the desktop panel, or clear all grants. A revocation affects future calls. It cannot undo a completed action.

The Wikipedia switch applies to this process only and is separate from remembered grants. With it on, try “search Wikipedia about Saturn”. SEVEN routes this through the registered search tool and asks before sharing the query each time. Denying a request leaves the network untouched. This switch only covers English and Hindi Wikipedia.

## Optional groups and web access

The Permissions panel shows active groups, tool counts and a short scope description in both layouts. Turn off all groups removes optional schemas for this process. Wikipedia and existing grants have independent controls. Read, change and potential data loss prompts show the requested target. Only approve actions you recognize.

**Block site** declines a page read and suppresses subsequent `read_webpage` and `browse_page` requests to that exact hostname until you unblock it, reset grants or restart. This does not filter other providers, subdomains or links opened by hand. **Source** cards open the reported service or page in your browser. They indicate where data came from and do not validate a model claim.
