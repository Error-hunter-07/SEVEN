# SEVEN desktop architecture

## Launch on Windows

Use the repository's Python 3.13 virtual environment, models and configuration
from [setup](../setup.md). Close the CLI before launching the desktop against
the same data. Build once from the repository root with Rust stable MSVC,
Visual Studio 2022 C++ Build Tools, Windows SDK and CMake installed.

```powershell
.\Desktop\build.ps1
.\Desktop\target\debug\seven.exe
```

Double-click that executable on subsequent launches. Rebuild after moving
the checkout or changing Rust or embedded assets. This is a development
build tied to the checkout. The CLI remains available via
`python -m LLMEngine.cli`.

## Ownership and startup

```mermaid
sequenceDiagram
    participant W as GPUI Kit window
    participant S as Rust supervisor thread
    participant P as Python Runtime.desktop
    participant A as Runtime.application
    W->>S: Mount splash and start supervisor
    S->>P: Spawn project Python with pipes
    P->>A: Enter application(require_chroma=True)
    A->>A: Acquire ownership and initialize SQLite
    A->>A: Start Chroma and bootstrap model servers
    A->>A: Require both collections and replay memory writes
    A->>A: Start workers and bind session memory
    A-->>P: Yield live turn service
    P-->>S: SEVEN_READY line
    S-->>W: Ready via async channel
    W->>W: Open chat and close splash
    loop One turn at a time
        W->>S: Enter or Send
        S->>P: JSON string on stdin
        P->>A: ask_result in the same session
        A-->>P: TurnResult
        P-->>S: JSON reply line
        S-->>W: Append reply and enable Send
    end
    W-->>S: Exit after last window closes
    S-->>P: stdin EOF
    P->>A: Exit context and flush session
    A->>A: Stop workers and servers, release ownership
```

- **Desktop/src/main.rs** configures the centered splash and last-window exit.
- **Desktop/src/splash.rs** owns presentation. The 263 × 308 window keeps the seven fixed.
  A glowing trail crosses in front and behind it until readiness, then
  fades into the original orbit and dot. Windows animation preferences are
  read at launch. After the orbit settles, the desktop opens a resizable chat window.
- **Desktop/src/chat.rs** keeps the current transcript in memory and allows
  one pending request. Replies appear as plain text when each turn finishes.
- **Desktop/src/backend.rs** handles blocking process I/O outside GPUI.
  A readiness line precedes newline-delimited JSON strings in private pipes.
  The writer and reader run independently so inference cannot block typing.
  No network listener, polling timer or duplicate model client is needed.
- **Runtime/desktop.py** reserves stdout for readiness and replies and routes library
  output away from it. The service stays live while stdin remains open.
  Messages go to the agent, including its tool policies. Closing during startup allows Python
  to finish initialization before observing EOF and running cleanup.
- **Runtime/application.py** retains exclusive data ownership. CLI sessions
  may run with degraded vector storage. Desktop startup requires both
  collections. Ready means a turn can be accepted, not that all queued jobs
  have finished or an inference request has been run.

## Failure handling and verification

A failed process launch, startup exception or unexpected backend exit shows
an error in the window. Check the repository virtual environment, model paths,
cached embedding model, ownership and logs. Close and relaunch after fixing
the cause. A hung backend can keep the splash visible until closed.

Run `python -m pytest -q -p no:cacheprovider` from the root. For a manual
smoke test set SEVEN_DATA_DIR and DEFAULT_PERSIST_DIR to separate fresh
temporary directories. Check that only the beam moves, the welcome screen
appears after initialization, Enter and Send each get a reply, and closing releases both model servers.
Repeat with an unavailable model and verify that Welcome never appears.

## Design references

[GPUI Kit](https://gpui-kit.com/) supplies the window and rendering APIs.
[Discord's motion guidance](https://support.discord.com/hc/en-us/articles/360040613412-Reduced-Motion-Setting)
describes its spinning launch logo and static reduced-motion variant.
The easing and duration here are SEVEN design choices.
The SVG follows the square Return concept in `Docs/LogoConcepts/Selected-09-Return`
and uses its orange against charcoal. The original concept files are local design inputs.
