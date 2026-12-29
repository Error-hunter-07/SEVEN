# SEVEN desktop implementation guide

This guide describes the current Windows development build. See the [desktop HLD](DesktopHLD.md) for design decisions, proposed interfaces and the roadmap.

## Launch on Windows

For optional Hindi and English dictation and spoken replies, see [Local voice](VoiceArchitecture.md). The voice worker uses a separate pipe and starts on demand.

1. Follow [setup](../setup.md) to prepare Python 3.13, the repository `.venv`, model paths and embedding cache. The initial embedding download requires explicit opt-in. Both Chroma collections must initialize.
2. Install stable Rust for MSVC, Visual Studio 2022 C++ Build Tools, the Windows SDK and CMake.
3. Close any CLI or desktop session using the same SQLite data directory.
4. From the repository root, build and launch the desktop.

```powershell
.\Desktop\build.ps1
.\Desktop\target\debug\seven.exe
```

Double-click the executable for subsequent launches. Rebuild after changing Rust, embedded SVGs or the checkout location. The executable resolves the Python project from the Cargo manifest directory recorded at compile time. Copying the executable alone does not install SEVEN.

To use the CLI separately, activate the environment and run `python -m LLMEngine.cli`.

## Source map

| File | Responsibility |
|---|---|
| [main.rs](../Desktop/src/main.rs) | Initialize GPUI Kit, center the splash and quit after the last window closes |
| [splash.rs](../Desktop/src/splash.rs) | Track readiness and hand the live session to chat |
| [orbit.rs](../Desktop/src/orbit.rs) | Draw a fading beam behind and across the stationary seven |
| [chat.rs](../Desktop/src/chat.rs) | Display the current transcript, composer, pending indicator and session status |
| [backend.rs](../Desktop/src/backend.rs) | Launch the Python child, read events and write requests outside the UI thread |
| [desktop.py](../Runtime/desktop.py) | Reserve the protocol stream and process messages sequentially |
| [application.py](../Runtime/application.py) | Own startup, storage, recovery, workers and shutdown |
| [agent_turn_service.py](../LLMEngine/agent_turn_service.py) | Execute and record each turn in the bound session |

## From launch to chat

```mermaid
sequenceDiagram
    participant W as GPUI window
    participant S as Rust supervisor
    participant P as Runtime.desktop
    participant A as Runtime.application
    W->>S: Show splash and start supervisor
    S->>P: Spawn project Python with private pipes
    P->>A: Enter application(require_chroma=True)
    A->>A: Acquire ownership and initialize SQLite
    A->>A: Start Chroma and check configured model servers
    A->>A: Recover memory writes, start workers and bind session
    A-->>P: Yield live turn service
    P-->>S: SEVEN_READY
    S-->>W: Ready
    W->>W: Resolve orbit, open chat and close splash
    loop One pending turn
        W->>S: Enter or Send
        S->>P: Chat request object
        P->>A: Call service.ask_result
        A-->>P: TurnResult
        P-->>S: Progress events and final reply object
        S-->>W: Append final text and enable Send
    end
    W-->>S: Close last window
    S-->>P: stdin EOF
    P->>A: Exit context and flush session
    A->>A: Stop workers and servers, release ownership
```

The 263 × 308 splash reads the Windows animation preference at launch. With motion enabled, the light follows the tilted orbit until startup succeeds, then settles into the original logo. With reduced motion the mark is static. Model loading time varies. Readiness means the turn service is available, even if background jobs remain.

The resizable chat opens with an empty transcript. Enter and Send use the same submission path. Blank messages are ignored. While a request is pending, a user can type the next message but must wait to submit it. Replies render as Markdown when inference finishes. Float switches the same session to a 360 × 60 prompt bar. The chevron opens a 360 × 324 panel with the latest reply, Memory, Tools and Activity. Full chat restores the main window. The desktop does not reload previous transcripts. Python retains responsibility for persisted turns and memories.

## Wire format

Rust launches the project interpreter with `-u -m Runtime.desktop`. Python reserves the original stdout pipe for protocol messages. The launcher discards child stderr. Application file logs are the primary diagnostic source.

| Direction | One line on the pipe | Meaning |
|---|---|---|
| Python → Rust | `SEVEN_READY` | Unquoted startup marker, once per successful launch |
| Rust → Python | `{"kind":"chat","text":"What is 8 plus 4?"}` | Submit a turn |
| Python → Rust | `{"kind":"progress","stage":"planning","tools":[]}` | Agent progress |
| Python → Rust | `{"kind":"reply","text":"12.","status":"completed","actions":[],"memories":[],"warnings":[],"persistence":"saved","turn":"example"}` | Completed turn |

Startup labels precede the readiness marker. The adapter calls `ask_result` and emits progress and structured receipts. The desktop opts into llama.cpp server-sent events. Provisional plain-text snapshots share the progress area until the final reply replaces them. Tool argument fragments stay in the backend until generation finishes. JSON escaping preserves Unicode and line boundaries. Chat cancellation remains unsupported. See the [desktop controls and protocol](../Desktop/README.md) for maintenance commands.

## Troubleshooting

| Symptom | What to check |
|---|---|
| Startup fails immediately | Check `.venv/Scripts/python.exe` and rebuild if the checkout moved. |
| Splash stays visible | Check model paths, server startup, embedding cache, memory initialization and directory ownership. A hung backend can keep the splash open. |
| CLI works but desktop fails | Desktop requires both semantic and episodic collections. The CLI permits degraded vector storage. |
| Thinking never clears | Inspect application logs. An invalid response line can be ignored and there is no per-turn desktop timeout. |
| Session ended | Check the backend logs and relaunch. Verify any tool action before resubmitting it. |
| Ownership unavailable after closing | Allow initialization or an active turn to return, then wait for shutdown to release the directory. |

Closing the window closes the input pipe. Python reads EOF when it next checks for a message. Closing during inference does not cancel an action already in progress.

## Verification

From the repository root, run the Python suite and check the Rust build.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
.\Desktop\build.ps1
```

For a manual test, use a fresh PowerShell session with temporary stores. These variables apply to that shell and its child processes.

```powershell
$testRoot = Join-Path $env:TEMP ("seven-ui-" + [guid]::NewGuid())
$env:SEVEN_DATA_DIR = Join-Path $testRoot "sqlite"
$env:DEFAULT_PERSIST_DIR = Join-Path $testRoot "chroma"
.\Desktop\target\debug\seven.exe
```

1. Confirm that only the beam moves and that chat opens after readiness.
2. Ask a simple question using Enter. Use Send for a follow-up that depends on the previous answer.
3. Confirm the transcript scrolls and submit stays unavailable while a reply is pending.
4. Close the window and verify both model servers stop. Repeat with reduced motion.
5. In an isolated test configuration, use an unavailable model and confirm the chat never opens.
