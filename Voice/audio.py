"""Bounded audio streaming. The audio callback never performs inference."""
from queue import Empty, Full, Queue
from threading import Event, Thread

from .interfaces import Recognizer, Synthesizer
from .text import chunks


def transcribe(frames, vad, model: Recognizer):
    def drain():
        while not vad.empty():
            samples = vad.front.samples
            vad.pop()
            if text := model.transcribe(samples):
                yield text

    for frame in frames:
        vad.accept_waveform(frame)
        yield from drain()
    vad.flush()
    yield from drain()


def listen(model, vad, stop, emit):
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

    def consume():
        while not stop.is_set() or not frames.empty():
            if overflow.is_set():
                raise BufferError
            try:
                yield frames.get(timeout=0.1)
            except Empty:
                if not stream.active:
                    break

    if stop.is_set():
        return
    with sd.InputStream(samplerate=16000, channels=1, dtype="float32",
                        blocksize=512, callback=capture) as stream:
        emit("listening")
        for phrase in transcribe(consume(), vad, model):
            emit("phrase", phrase)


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
