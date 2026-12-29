# SEVEN desktop

Run `.\Desktop\build.ps1` from the checkout and open `Desktop\target\debug\seven.exe`.
See [setup](../setup.md) for the local Python environment, model servers and embedding cache.
Set `SEVEN_DISPLAY_NAME` to override the greeting's default Windows profile folder name.

## Controls

For optional Hindi and English dictation and spoken replies, see the
[local voice setup and controls](../Voice/README.md).

- Enter sends one message. Shift + Enter inserts a newline. Type the next draft while waiting.
- Float turns the same window into a 360 × 60 prompt bar. Drag the logo to move it.
  The down chevron opens a 360 × 324 panel with Memory, Tools, Activity and the latest
  response. Sending also opens the panel. Escape dismisses a menu first, then collapses
  the panel. The diagonal arrow or Full chat restores the main conversation and draft.
  On Windows the bar stays on top and requests a blurred backdrop. Windows composition
  and transparency settings affect its appearance. Dimensions are in logical pixels.
- Memory and Tools list registered capabilities. Ask in chat to use them.
- Click a receipt to see individual attempts. A blocked attempt can precede a successful one.
  The green memory panel requires a completed journal entry and current vector record.
- Hover to copy a message or see its local timestamp. Code blocks have a separate Copy control.
- The top right activity menu lists failed jobs, running jobs and pending graph work.
  Retry requeues one dead job. Consolidation runs the existing bounded sleep cycle.
  Inspect requests the most recent interrupted action. Close the window to end the session.

## Desktop protocol

Rust owns the view and launches the Python chat worker. Each UTF-8 line on stdin is a JSON
object with a kind. Python emits startup objects followed by the literal SEVEN_READY line.
Subsequent stdout lines are JSON events. Stderr is separate. EOF ends the session.

| Request | Events |
| --- | --- |
| hello | greeting and registered tool names |
| chat with text | progress and optional preview events, then one reply with text, status, persistence, actions, warnings and verified memory changes |
| activity | failed jobs and queue counts |
| retry with id, sleep | activity with a result note |
| resume with optional id | resume report |

Each `preview.text` replaces the pending plain-text draft in both layouts. A later
progress event can replace it when the model requests tools. Only `reply` creates
a transcript entry, renders Markdown and starts optional speech playback.

The child serializes turns and maintenance. Idle queue snapshots refresh every five seconds.
Full replies use GPUI Kit Markdown. Remote images are disabled and only HTTP(S) links open
on deliberate clicks. Progress contains stage identifiers and tool names, excluding model
reasoning and tool arguments. The transcript is local to this window.

## Session controls

In chat or the expanded floating companion, select the current mode to switch between [Conversation, Talking and Sleep](../Docs/VoiceArchitecture.md#interaction-modes). Open [Permissions](../Docs/ToolPermissions.md#managing-access) to review or revoke grants and enable Wikipedia for this session.
