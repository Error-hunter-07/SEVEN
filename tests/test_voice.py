"""Voice pipeline tests without model downloads or real audio devices."""
import sys
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from Voice.audio import listen, speak
from Voice.text import chunks


def test_language_switches_and_markdown():
    text = "**Hello** नमस्ते। [Seven](https://local)\n```py\nprint(123)\n```"
    assert list(chunks(text)) == [("en", "Hello"), ("hi", "नमस्ते।"), ("en", "Seven")]
    assert all(len(part) <= 150 for _, part in chunks("नमस्ते " * 90))


def test_spoken_cache_alias_only_changes_whole_words():
    assert list(chunks("Clear the Cache and cacheable files.")) == [
        ("en", "Clear the cash and cacheable files.")
    ]


class Detector:
    """Hold the last frame until the caller flushes."""
    front = None
    pending = None

    def accept_waveform(self, frame):
        self.front = self.pending
        self.pending = SimpleNamespace(samples=frame)

    def is_speech_detected(self):
        return True

    def empty(self):
        return self.front is None

    def pop(self):
        self.front = None

    def flush(self):
        self.front = self.pending


def test_capture_preserves_order_and_flushes_on_stop(monkeypatch):
    stop = Event()
    events = []

    class Input:
        def __init__(self, callback, **kwargs):
            self.capture = callback

        def __enter__(self):
            data = np.zeros((512, 1), dtype=np.float32)
            for value in (1, 2):
                data.fill(value)
                self.capture(data, 512, None, SimpleNamespace(input_overflow=False))
            stop.set()
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=Input))
    model = SimpleNamespace(transcribe=lambda data: str(int(data[0])))
    listen(model, Detector(), stop, lambda *event: events.append(event))
    assert events == [
        ("listening",), ("speech",), ("transcribing",), ("phrase", "1"),
        ("transcribing",), ("phrase", "2"),
    ]


def test_silent_mic_gives_feedback(monkeypatch):
    stop = Event()
    events = []

    class SilentInput:
        def __init__(self, callback, **kwargs):
            self.callback = callback

        def __enter__(self):
            frame = np.zeros((512, 1), dtype=np.float32)
            for _ in range(96):
                self.callback(frame, 512, None, SimpleNamespace(input_overflow=False))
            stop.set()
            return self

        def __exit__(self, *args):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=SilentInput))
    vad = SimpleNamespace(accept_waveform=lambda frame: None, empty=lambda: True,
                          is_speech_detected=lambda: False, flush=lambda: None)
    listen(None, vad, stop, lambda *event: events.append(event))
    assert events.count(("level", "0")) == 24
    assert ("quiet",) in events
    assert events[-1] == ("error", "Mic silent. Check mute and input.")


@pytest.mark.parametrize("cancel", [False, True])
def test_playback_and_interruption(monkeypatch, cancel):
    stop = Event()
    writes = []
    events = []

    class Output:
        def __init__(self, **kwargs):
            assert kwargs["samplerate"] == 44100

        def __enter__(self):
            return self

        def write(self, samples):
            writes.append(samples[0])
            if cancel:
                stop.set()

        def abort(self):
            events.append("abort")

        def __exit__(self, *args):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(OutputStream=Output))
    model = SimpleNamespace(sample_rate=44100, synthesize=lambda text, lang: [lang] * 2048)
    speak(model, "Hello नमस्ते", stop, events.append)
    assert writes == (["en"] if cancel else ["en", "en", "hi", "hi"])
    assert events == (["speaking", "abort"] if cancel else ["speaking"])


def test_worker_recovers_from_missing_device():
    # Use the real JSON pipe with fake providers to exercise stop and reuse.
    import json
    import subprocess

    script = """
import sys, types
from Voice import models
from Voice.__main__ import main
import threading, os
watchdog = threading.Timer(12, lambda: os._exit(1))
watchdog.daemon = True
watchdog.start()
sys.modules["sherpa_onnx"] = types.SimpleNamespace()
models.recognizer = lambda: None
models.detector = lambda: types.SimpleNamespace(flush=lambda: None, empty=lambda: True)
class Input:
    active = True
    attempts = 0
    def __init__(self, **kwargs):
        Input.attempts += 1
        if Input.attempts == 1:
            raise OSError('No microphone')
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
sys.modules['sounddevice'] = types.SimpleNamespace(InputStream=Input)
main()
"""
    with subprocess.Popen([sys.executable, "-u", "-c", script], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True) as proc:
        try:
            def send(kind):
                print(json.dumps({"kind": kind}), file=proc.stdin, flush=True)

            def receive():
                return json.loads(proc.stdout.readline())["state"]

            send("listen")
            assert receive() == "error"
            assert receive() == "idle"
            for _ in range(2):
                send("listen")
                assert receive() == "listening"
                send("stop")
                assert receive() == "error"  # No frames arrived before Stop.
                assert receive() == "idle"
            proc.stdin.close()
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()


def test_talking_includes_soft_onset_and_ends_after_silence(monkeypatch):
    # The detector misses frame one. Capture should restore it without
    # needing a manual stop or reading from an actual microphone.
    class LateDetector(Detector):
        count = 0

        def accept_waveform(self, frame):
            self.count += 1
            if self.count == 2:
                self.front = SimpleNamespace(start=512, samples=frame)

        def is_speech_detected(self):
            return False

    class Input:
        active = False

        def __init__(self, callback, **kwargs):
            self.capture = callback

        def __enter__(self):
            for value in [1, 2] + [0] * 25:
                frame = np.full((512, 1), value, dtype=np.float32)
                self.capture(frame, 512, None, SimpleNamespace(input_overflow=False))
            return self

        def __exit__(self, *_):
            pass

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=Input))
    model = SimpleNamespace(transcribe=lambda data: str(data[::512].tolist()))
    events = []
    listen(model, LateDetector(), Event(), lambda *e: events.append(e), hands_free=True)
    assert [e for e in events if e[0] == "phrase"] == [("phrase", "[1.0, 2.0]")]
