"""CPU-only, lazy Sherpa providers. No downloads during app startup."""
from functools import cached_property, lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".cache" / "voice"
ASR = "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25"
TTS = "sherpa-onnx-supertonic-3-tts-int8-2026-05-11"


def asset(folder, name):
    path = ROOT / folder / name
    if not path.exists():
        raise FileNotFoundError(name)
    return str(path)


class Qwen:
    # Start capture immediately. Load the decoder on the first speech segment
    # while PortAudio continues buffering the microphone.
    @cached_property
    def engine(self):
        import sherpa_onnx as sherpa
        return sherpa.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=asset(ASR, "conv_frontend.onnx"),
            encoder=asset(ASR, "encoder.int8.onnx"),
            decoder=asset(ASR, "decoder.int8.onnx"),
            tokenizer=asset(ASR, "tokenizer"), num_threads=4,
        )

    def transcribe(self, samples):
        stream = self.engine.create_stream()
        stream.accept_waveform(16000, samples)
        self.engine.decode_stream(stream)
        return stream.result.text.strip()


class Supertonic:
    def __init__(self):
        import sherpa_onnx as sherpa
        config = sherpa.OfflineTtsConfig()
        config.model.num_threads = 4
        config.model.supertonic = sherpa.OfflineTtsSupertonicModelConfig(
            duration_predictor=asset(TTS, "duration_predictor.int8.onnx"),
            text_encoder=asset(TTS, "text_encoder.int8.onnx"),
            vector_estimator=asset(TTS, "vector_estimator.int8.onnx"),
            vocoder=asset(TTS, "vocoder.int8.onnx"),
            tts_json=asset(TTS, "tts.json"),
            unicode_indexer=asset(TTS, "unicode_indexer.bin"),
            voice_style=asset(TTS, "voice.bin"),
        )
        self.engine = sherpa.OfflineTts(config)
        self.sample_rate = self.engine.sample_rate

    def synthesize(self, text, language):
        import numpy as np
        import sherpa_onnx as sherpa
        config = sherpa.GenerationConfig()
        config.num_steps = 8
        config.extra = {"lang": language}  # The binding returns a copy on read.
        return np.asarray(self.engine.generate(text, config).samples, dtype=np.float32)


def detector():
    import sherpa_onnx as sherpa
    config = sherpa.VadModelConfig()
    config.sample_rate = 16000
    config.silero_vad.model = asset("", "silero_vad.onnx")
    config.silero_vad.min_silence_duration = 0.48
    config.silero_vad.max_speech_duration = 7
    return sherpa.VoiceActivityDetector(config, buffer_size_in_seconds=30)


recognizer = lru_cache(maxsize=1)(Qwen)
synthesizer = lru_cache(maxsize=1)(Supertonic)
