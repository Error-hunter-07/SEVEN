# Local voice in SEVEN

The Windows desktop supports Hindi and English dictation and spoken replies in both the full chat and the floating companion. This is a working baseline. Recognition accuracy, mixed-language pronunciation and latency vary with the speaker, microphone and CPU.

## Setup and first use

Complete the [desktop prerequisites](DesktopArchitecture.md#launch-on-windows). From the repository root, run these commands with SEVEN closed.

```powershell
.\Voice\setup.ps1
.\.venv\Scripts\python.exe -X utf8 -m Voice.smoke
.\Desktop\build.ps1
.\Desktop\target\debug\seven.exe
```

[Setup](../Voice/setup.ps1) installs the [optional dependencies](../Voice/requirements.txt) in the existing virtual environment, downloads the model assets and verifies their SHA-256 hashes. It extracts the archives under `.cache/voice`. Keep that directory local. Voice inference runs offline after setup. Text chat can run without these assets.

In the default **Conversation** mode, follow these steps.

1. Select the microphone. The compact bar expands. Wait for **Listening** and check that the meter moves as you speak.
2. Pause between phrases. Watch for **Speech detected** and **Transcribing**. Each completed phrase appears in the current draft.
3. Select the stop square, wait for the last phrase, edit the text and press Enter. Dictation alone never sends a message or invokes a tool.
4. Use **Read aloud** for the latest answer or enable **Audio on** for future answers in this session. Automatic playback starts disabled. Stop playback with the square or submit another message.

## Interaction modes

The current mode button opens a selector in full chat and the expanded companion. The microphone remains available on the compact bar.

- **Conversation** supports manual dictation and optional spoken replies.
- **Talking** starts listening when the composer is empty. It submits recognized speech after a pause, reads the completed reply, then listens again. A pre-existing or edited draft needs manual submission. Slash commands also require manual submission. Stop or opening Permissions exits Talking. Tool approval remains a separate click.
- **Sleep** stops voice capture and playback. Mic, Wake or sending a message returns to Conversation. This is voice standby. It does not run memory consolidation, unload models or cancel work already submitted.

Silero marks the end of a segment after about 480 ms of silence. Hands-free capture waits for another 20 quiet frames (640 ms) and drains queued input before closing. Decoder latency can extend that interval. To recover soft opening words, a bounded in-memory frame history supplies up to 750 ms before each detected segment, excluding samples already transcribed.

## Process and data flow

```mermaid
flowchart LR
    Mic["Default microphone"] --> VAD["Silero VAD"]
    VAD --> ASR["Qwen3-ASR 0.6B INT8"]
    ASR -->|Completed phrase| Draft["GPUI draft"]
    Draft -->|User submits| Agent["Runtime.desktop"]
    Agent -->|Complete reply| Chat["GPUI transcript"]
    Chat -->|Playback requested| Text["Prepare spoken text"]
    Text --> TTS["Supertonic 3 INT8"]
    TTS --> Out["Default audio output"]
    subgraph Worker["Optional Python voice process"]
        VAD
        ASR
        Text
        TTS
    end
```

[The Rust supervisor](../Desktop/src/backend.rs) launches `python -u -m Voice` on demand. The [GPUI controller](../Desktop/src/chat/voice.rs) shares voice state across both layouts. The [worker](../Voice/__main__.py) loads native bindings before blocking on further commands to avoid a Windows DLL import deadlock. It runs one audio job at a time. Closing the command pipe requests shutdown.

Raw microphone audio stays in the worker's memory. The worker writes no recordings and has no direct connection to the agent, tools or memory stores. Once submitted, dictated text follows the same persistence rules as typed messages.

### Recognition

[Audio capture](../Voice/audio.py) receives mono float32 audio at 16 kHz in 512-sample frames. The device callback copies frames into a bounded queue of 320 frames, about 10 seconds. The consumer reports peak levels every four frames and passes audio to Silero. A moving meter confirms input, while speech detection is a separate signal.

Silero uses a 480 ms silence threshold and a seven-second speech limit. Stop drains queued frames and flushes the detector. [Qwen](../Voice/models.py) loads its decoder on the first speech segment, then reuses it. The first transcription can take longer. Qwen detects language per segment and delivers completed phrases. The UI reads the latest draft before appending each phrase, preserving edits made during recognition.

### Playback

The agent supplies a complete answer. [Speech preparation](../Voice/text.py) skips fenced code and URLs, preserves Markdown link labels and applies spoken aliases such as “cache” to “cash”. It splits prose into chunks of up to 150 characters and routes Devanagari to Hindi and Latin text to English. Romanized Hindi can sound English. The visible answer stays unchanged.

Supertonic produces mono 44.1 kHz audio. A producer can queue two chunks ahead of playback. The consumer writes blocks of up to 1,024 samples and checks for cancellation between writes. Stop discards pending playback, though an active model call can delay the next job. Listening and speaking are mutually exclusive. There is no wake word. Audio playback starts after the final chat reply.

### Worker protocol

Each line on the private pipe is a JSON object. Commands use `kind` and events use `state`. The assistant protocol remains separate.

| Direction | Message | Meaning |
| --- | --- | --- |
| Desktop to worker | `{"kind":"listen"}` | Open the default input |
| Desktop to worker | `{"kind":"speak","text":"Hello"}` | Prepare and play a reply |
| Desktop to worker | `{"kind":"stop"}` | Finish capture or interrupt playback |
| Worker to desktop | `listening`, `level`, `quiet` | Stream opened, meter value from 0 to 5 in `text`, or near-silent input |
| Worker to desktop | `speech`, `transcribing`, `phrase`, `unclear` | Detection, decoding, recognized draft text or an empty result |
| Worker to desktop | `speaking` | First audio chunk is ready for playback |
| Worker to desktop | `error`, `idle` | Display the recovery hint in `text` on failure. Every finished job returns to idle |

For a provider change, implement the [recognizer or synthesizer contract](../Voice/interfaces.py), update the [model factories](../Voice/models.py) and pin matching assets in setup. Keep device handling and text preparation independent of the model.

## Verification and troubleshooting

| Check | Expected result |
| --- | --- |
| `.\.venv\Scripts\python.exe -m pytest -q tests/test_voice.py` | [Device-free tests](../tests/test_voice.py) cover ordering, silence, cancellation, pronunciation and worker reuse after failure |
| `.\.venv\Scripts\python.exe -X utf8 -m Voice.smoke` | [Model loopback](../Voice/smoke.py) synthesizes and recognizes both languages. Inspect “New Delhi” and “मौसम” in the output. The script checks for nonempty text only |
| Physical microphone in both layouts | Speak once in each language, pause, stop and verify draft accuracy before sending. Confirm edits survive a second phrase |
| Physical playback | Try Read aloud, automatic playback and Stop mid-reply. Verify another turn still works |

If the meter stays flat, check Windows microphone permissions, mute and the default recording device. Run `.\.venv\Scripts\python.exe -m sounddevice` to list devices. The input must accept mono 16 kHz and the output mono 44.1 kHz. If the meter moves but the draft stays empty, pause, stop and check the recognition status. If an overrun occurs, review the draft for missing words. Use shorter utterances and retry with less CPU load.

The loopback bypasses physical devices. It cannot establish accuracy for a particular speaker, background noise or a live Hindi-English conversation.
