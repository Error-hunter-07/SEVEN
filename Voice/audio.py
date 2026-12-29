"""Bounded audio streaming. The audio callback never performs inference."""
from collections import deque
from queue import Empty, Full, Queue
from threading import Event, Thread

from .interfaces import Recognizer, Synthesizer
from .text import chunks


def transcribe(frames, vad, model: Recognizer, emit=None):
    # Silero can detect a soft onset half a second late. Keep enough frames
    # for the longest VAD segment (7 s) plus silence and 750 ms of pre-roll.
    history = deque(maxlen=300)
    offset = previous_end = 0

    def drain():
        nonlocal previous_end
        while not vad.empty():
            segment = vad.front
            samples = segment.samples
            start = getattr(segment, "start", None)
            if start is not None:
                import numpy as np
                first = max(previous_end, start - 12000)
                prefix = [frame[max(0, first-pos):start-pos] for pos, frame in history
                          if pos < start and pos + len(frame) > first]
                previous_end = start + len(samples)
                if prefix:
                    samples = np.concatenate([*prefix, samples])
            vad.pop()
            if emit:
                emit("transcribing")
            if text := model.transcribe(samples):
                yield text
            elif emit:
                emit("unclear")

    detected = False
    for frame in frames:
        history.append((offset, frame))
        offset += len(frame)
        vad.accept_waveform(frame)
        if emit:
            speaking = vad.is_speech_detected()
            if speaking and not detected:
                emit("speech")
            detected = speaking
        yield from drain()
    vad.flush()
    yield from drain()


class MicrophoneError(Exception):
    """A device failure with a user-facing recovery hint."""


def listen(model, vad, stop, emit, *, hands_free=False):
    import sounddevice as sd
    frames = Queue(maxsize=320)
    overflow = Event()

    def capture(data, count, timing, status):
        if stop.is_set():
            raise sd.CallbackStop
        try:
            if status.input_overflow:
                raise Full
            frames.put_nowait(data[:, 0].copy())
        except Full:
            overflow.set()
            raise sd.CallbackStop

    peak = 0.0

    def consume():
        nonlocal peak
        level = 0.0
        count = 0
        timeouts = 0
        trailing = 0
        while not stop.is_set() or not frames.empty():
            if overflow.is_set():
                raise BufferError
            try:
                frame = frames.get(timeout=0.1)
            except Empty:
                if stop.is_set():
                    break
                timeouts += 1
                if not stream.active or timeouts >= 30:
                    raise MicrophoneError("No input. Check your default mic.")
                continue
            timeouts = 0
            level = max(level, float(abs(frame).max()))
            peak = max(peak, level)
            count += 1
            # Four 32 ms frames per update. Never send raw audio to GPUI.
            if count % 4 == 0:
                emit("level", str(min(5, round(level ** 0.5 * 12))))
                level = 0.0
            if count == 96 and peak < 0.001:
                emit("quiet")
            yield frame
            # In talking mode, allow another ~640 ms beyond the VAD pause.
            # Drain buffered frames first so a slow decoder cannot split a turn.
            if hands_free and received:
                trailing = 0 if vad.is_speech_detected() else trailing + 1
                if trailing >= 20 and frames.empty():
                    break

    if stop.is_set():
        return
    received = False
    try:
        stream = sd.InputStream(samplerate=16000, channels=1, dtype="float32",
                                blocksize=512, callback=capture)
    except sd.PortAudioError as exc:
        raise MicrophoneError("Can't open mic. Check Windows input settings.") from exc
    with stream:
        emit("listening")
        for phrase in transcribe(consume(), vad, model, emit):
            received = True
            emit("phrase", phrase)
    if not received:
        emit("error", "Mic silent. Check mute and input." if peak < 0.001
             else "No speech recognized. Try again.")


def speak(model: Synthesizer, text, stop, emit):
    import sounddevice as sd
    # Overlap synthesis of the next phrase with playback of the previous one.
    audio = Queue(maxsize=2)
    finished = Event()
    errors = []

    def produce():
        try:
            for language, phrase in chunks(text):
                if stop.is_set():
                    return
                samples = model.synthesize(phrase, language)
                while not stop.is_set():
                    try:
                        audio.put(samples, timeout=0.1)
                        break
                    except Full:
                        continue
        except Exception as exc:
            errors.append(exc)
        finally:
            finished.set()

    producer = Thread(target=produce)
    producer.start()
    played = False
    try:
        with sd.OutputStream(samplerate=model.sample_rate, channels=1, dtype="float32") as out:
            while not stop.is_set() and (not finished.is_set() or not audio.empty()):
                try:
                    samples = audio.get(timeout=0.1)
                except Empty:
                    continue
                if not played:
                    emit("speaking")
                    played = True
                for i in range(0, len(samples), 1024):
                    if stop.is_set():
                        out.abort()
                        return
                    out.write(samples[i:i + 1024])
        if errors:
            raise errors[0]
        if not played and not stop.is_set():
            emit("error", "No speakable text")
    finally:
        stop.set()
        producer.join()
