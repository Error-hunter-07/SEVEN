# Local voice for SEVEN

## Windows setup

Start with the [project environment](../setup.md). From the checkout run

```powershell
.\Voice\setup.ps1
.\.venv\Scripts\python.exe -X utf8 -m Voice.smoke
.\Desktop\build.ps1
.\Desktop\target\debug\seven.exe
```

Setup installs optional packages into the existing virtual environment and downloads
SHA-256 checked model archives plus Silero VAD to `.cache/voice`. The smoke test
synthesizes English and Hindi samples and transcribes them without using any devices.
Look for “New Delhi” and “मौसम” in the output. The app can run offline after setup.

## Using voice

Choose **Talking** for automatic submission after pauses and spoken replies. Stop returns to **Conversation**. Choose **Sleep** to pause voice until you select Mic, Wake or send a message. See [interaction modes](../Docs/VoiceArchitecture.md#interaction-modes) for draft handling.

For manual input in **Conversation**

- Select the **microphone icon** in either window. Wait for **Listening** before speaking.
  The meter shows incoming sound. If it stays flat, check the Windows default input and mute setting.
  The compact bar expands automatically. Pause between phrases to see text appear.
- Select the **stop square** and wait for the final segment. Edit the draft and press Enter to send.
  No recording is saved by the voice worker. Submitted text follows normal chat persistence.
- **Audio on** enables automatic playback of future replies for this session.
  **Read aloud** plays the latest reply once. **Stop** interrupts playback.
  A new submission interrupts the previous reply as well.
- The default input must support mono 16 kHz and the output must support mono 44.1 kHz.
  If a device is unavailable, check Windows permissions and default devices, then retry.
  Text chat works independently.

## Architecture and streaming limits

GPUI starts `python -u -m Voice` on demand. Its JSON lines pipe is separate from the
agent session. Commands are `listen`, `speak` with a text field, and `stop`. Events
carry a state of `listening`, `level`, `quiet`, `speech`, `transcribing`, `unclear`, `phrase`,
`speaking`, `error` or `idle`. The text field carries a meter level, a recognized
phrase or an error. A single active job prevents the microphone from
transcribing SEVEN's own playback. Closing the pipe requests shutdown.

- `interfaces.py` defines the recognizer and synthesizer contracts. `models.py` caches
  [Qwen3-ASR 0.6B](https://k2-fsa.github.io/sherpa/onnx/qwen3-asr/pretrained.html)
  and [Supertonic 3](https://k2-fsa.github.io/sherpa/onnx/tts/supertonic.html)
  CPU models separately. The first use of each can take longer.
- `audio.py` streams 512-sample frames through a bounded queue to Silero.
  Qwen auto-detects language per segment. A pause of roughly half a second,
  the configured speech limit of seven seconds, or Stop ends a segment.
  Recognition produces completed phrases without partial word predictions.
- The agent supplies a complete reply. `text.py` skips fenced code and URLs,
  splits prose into short chunks, and routes Devanagari to Hindi and Latin
  script to English. Romanized Hindi may sound English. There is no translation.
  Playback overlaps generation of later chunks. Stop can discard pending audio,
  though an in-flight model call may need to finish before the next command.

Run `.\.venv\Scripts\python.exe -m pytest tests/test_voice.py` for device-free tests.
