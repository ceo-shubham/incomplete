"""Audio: sources (WAV, mic), energy VAD, pluggable STT, voice pipeline."""

from .hotkey import capture_hotkey_utterance
from .sources import mic_chunks, read_wav, wav_chunks, write_wav
from .stt import FakeSTT, make_stt
from .vad import EnergyVAD, rms_dbfs
from .voice import VoiceEvent, VoicePipeline

__all__ = [
    "EnergyVAD",
    "FakeSTT",
    "VoiceEvent",
    "VoicePipeline",
    "capture_hotkey_utterance",
    "make_stt",
    "mic_chunks",
    "read_wav",
    "rms_dbfs",
    "wav_chunks",
    "write_wav",
]
