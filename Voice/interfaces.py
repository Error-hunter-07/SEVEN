"""Model boundaries. Samples are mono normalized float32 PCM."""
from typing import Protocol
import numpy as np


class Recognizer(Protocol):
    def transcribe(self, samples: np.ndarray) -> str:
        """Decode one 16 kHz speech segment."""
        ...


class Synthesizer(Protocol):
    sample_rate: int

    def synthesize(self, text: str, language: str) -> np.ndarray: ...
