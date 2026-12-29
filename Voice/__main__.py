"""The desktop owns this child. Only explicit user commands open devices."""
import json
import os
import sys
from threading import Event, Thread


def main():
    events = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="ascii")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdin.reconfigure(encoding="utf-8")

    def emit(state, text=""):
        print(json.dumps(dict(state=state, text=text)), file=events, flush=True)

    stop = Event()

    def run(command):
        try:
            if command["kind"] == "listen":
                audio.listen(models.recognizer(), models.detector(), stop, emit,
                             hands_free=command.get("hands_free") is True)
            elif command["kind"] == "speak":
                audio.speak(models.synthesizer(), command["text"], stop, emit)
        except (ImportError, FileNotFoundError):
            emit("error", "Run Voice/setup.ps1 to install voice")
        except audio.MicrophoneError as exc:
            emit("error", str(exc))
        except BufferError:
            emit("error", "Audio overrun. Check your draft.")
        except Exception:
            emit("error", "Voice unavailable. Check audio device and models.")
        finally:
            emit("idle")

    worker = None
    try:
        for line in sys.stdin:
            command = json.loads(line)
            if command["kind"] == "stop":
                stop.set()
                continue
            if worker:
                worker.join()
            # On Windows a DLL import on another thread can deadlock with
            # a blocking stdin read. Load native bindings on this thread
            # before starting the first job. Model weights stay lazy.
            try:
                from . import audio, models
                import sherpa_onnx  # noqa: F401
                import sounddevice  # noqa: F401
            except (ImportError, OSError):
                emit("error", "Run Voice/setup.ps1 to install voice")
                emit("idle")
                continue
            stop.clear()
            worker = Thread(target=run, args=(command,))
            worker.start()
    finally:
        stop.set()
        if worker:
            worker.join()


if __name__ == "__main__":
    main()
