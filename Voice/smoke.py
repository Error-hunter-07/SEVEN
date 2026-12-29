"""Offline loopback using actual models, no microphone or speakers."""
import numpy as np

from .audio import transcribe
from .models import synthesizer, recognizer, detector


def main():
    voice = synthesizer()
    model = recognizer()
    for language, phrase in [("en", "What time is it in New Delhi?"),
                             ("hi", "नमस्ते, आज मौसम कैसा है?")]:
        pcm = voice.synthesize(phrase, language)
        samples = np.interp(np.arange(0, len(pcm), voice.sample_rate / 16000),
                            np.arange(len(pcm)), pcm).astype(np.float32)
        padded = np.pad(samples, (8192, 16384))
        frames = (padded[i:i+512] for i in range(0, len(padded)-511, 512))
        result = " ".join(transcribe(frames, detector(), model))
        print(language, result, flush=True)
        if not result:
            raise RuntimeError("Empty loopback transcript")


if __name__ == "__main__":
    main()
