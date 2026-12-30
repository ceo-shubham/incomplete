"""GPU Voice I/O for ASONE: OpenWhispr/CUDA Whisper STT + OmniVoice Hinglish TTS."""

from __future__ import annotations

import io
import os
import subprocess
import threading
import time
import wave
import winsound
from collections import deque
from pathlib import Path
from typing import Any

import httpx

from asone.config import Settings, load_settings


HALLUCINATION_PHRASES = {
    "thank you",
    "thank you.",
    "thanks for watching",
    "thanks for watching.",
    "you",
    "bye",
    "bye.",
    "subtitle",
    "subtitles",
}

COMMAND_PROMPT = (
    "ASONE, open Google Chrome, open VS Code, open Notepad, open File Explorer, "
    "check Desktop, Downloads, GitHub, Gmail, Resend, Gemini."
)


def _ensure_cuda_dlls(settings: Settings) -> None:
    """Expose CUDA DLLs from OmniVoice's PyTorch venv on Windows if available."""
    torch_lib = settings.omnivoice_python.parent.parent / "Lib" / "site-packages" / "torch" / "lib"
    if torch_lib.exists() and hasattr(os, "add_dll_directory"):
        os.add_dll_directory(str(torch_lib))
        os.environ["PATH"] = f"{torch_lib};{os.environ.get('PATH', '')}"


class VoiceInterface:
    """Handles GPU speech-to-text (OpenWhispr / faster-whisper) and OmniVoice TTS."""

    def __init__(self, settings: Settings | None = None, whisper_model: str | None = None) -> None:
        self.settings = settings or load_settings()
        self.model_name = whisper_model or self.settings.whisper_model
        self._whisper = None
        self._tts_proc: subprocess.Popen[str] | None = None

    def _load_whisper(self):
        if self._whisper is not None:
            return self._whisper
        _ensure_cuda_dlls(self.settings)
        from faster_whisper import WhisperModel

        try:
            self._whisper = WhisperModel(self.model_name, device="cuda", compute_type="float16")
        except Exception:
            self._whisper = WhisperModel(self.model_name, device="cpu", compute_type="int8")
        return self._whisper

    def ensure_omnivoice(self, timeout_s: float = 45.0) -> bool:
        """Start the local OmniVoice GPU TTS worker if it is not already running."""
        try:
            r = httpx.get(f"{self.settings.omnivoice_url}/health", timeout=1.5)
            if r.status_code == 200:
                return True
        except Exception:
            pass

        if not self.settings.omnivoice_python.exists():
            return False

        worker_script = Path(__file__).resolve().parent / "omnivoice_worker.py"
        cmd = [
            str(self.settings.omnivoice_python),
            str(worker_script),
            "--port",
            self.settings.omnivoice_url.rsplit(":", 1)[-1],
        ]
        if self.settings.omnivoice_ref_audio is not None:
            cmd.extend(["--ref-audio", str(self.settings.omnivoice_ref_audio)])

        self._tts_proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                r = httpx.get(f"{self.settings.omnivoice_url}/health", timeout=1.5)
                if r.status_code == 200:
                    return True
            except Exception:
                pass
            time.sleep(1.0)
        return False

    def transcribe_wav_bytes(self, wav_bytes: bytes, use_vad: bool = False) -> str:
        """Transcribe English WAV audio via OpenWhispr if active, else English-locked GPU faster-whisper."""
        try:
            files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
            data_fields = {"language": self.settings.whisper_language}
            resp = httpx.post(f"{self.settings.openwhispr_url}/inference", files=files, data=data_fields, timeout=15.0)
            if resp.status_code == 200:
                data = resp.json()
                text = (data.get("text") or "").strip()
                if text:
                    return text
        except Exception:
            pass

        model = self._load_whisper()
        lang = None if self.model_name.endswith(".en") else self.settings.whisper_language
        kwargs: dict[str, Any] = {
            "language": lang,
            "initial_prompt": COMMAND_PROMPT,
            "condition_on_previous_text": False,
            "beam_size": 5,
            "no_speech_threshold": 0.6,
            "log_prob_threshold": -1.1,
            "vad_filter": use_vad,
        }
        if use_vad:
            kwargs["vad_parameters"] = {"threshold": 0.45, "min_speech_duration_ms": 220, "min_silence_duration_ms": 450}

        segments, _ = model.transcribe(io.BytesIO(wav_bytes), **kwargs)
        kept = []
        for seg in segments:
            if getattr(seg, "no_speech_prob", 0.0) >= 0.65:
                continue
            txt = seg.text.strip()
            if txt:
                kept.append(txt)
        result = " ".join(kept).strip()
        if result.lower() in HALLUCINATION_PHRASES:
            return ""
        return result

    def _normalize_to_wav(self, audio: Any, sample_rate: int = 16000) -> bytes | None:
        """Normalize quiet laptop mic audio cleanly to 16-bit PCM WAV, rejecting near-silence."""
        import numpy as np

        peak = float(np.max(np.abs(audio)))
        if peak < 0.005:
            return None
        gain = min(0.6 / peak, 18.0)
        boosted = np.clip(audio * gain, -1.0, 1.0)
        pcm16 = (boosted * 32767.0).astype(np.int16)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm16.tobytes())
        return buf.getvalue()

    def listen_once(self, max_seconds: float = 12.0, sample_rate: int = 16000) -> str:
        """Record from mic with automatic silence cutoff and transcribe on GPU."""
        import numpy as np
        import sounddevice as sd

        chunk_samples = int(sample_rate * 0.2)
        chunks: list[Any] = []
        heard_speech = False
        silent_chunks = 0
        max_chunks = int(max_seconds / 0.2)

        with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
            for _ in range(max_chunks):
                data, _ = stream.read(chunk_samples)
                mono = np.squeeze(data).copy()
                chunks.append(mono)
                rms = float(np.sqrt(np.mean(mono * mono)))
                if rms > 0.005:
                    heard_speech = True
                    silent_chunks = 0
                elif heard_speech:
                    silent_chunks += 1
                    if silent_chunks >= 5:
                        break

        if not chunks or not heard_speech:
            return ""
        wav_bytes = self._normalize_to_wav(np.concatenate(chunks), sample_rate=sample_rate)
        if not wav_bytes:
            return ""
        return self.transcribe_wav_bytes(wav_bytes, use_vad=True)

    def listen_until_utterance(
        self,
        stop_event: threading.Event,
        active_event: threading.Event,
        pause_event: threading.Event,
        sample_rate: int = 16000,
        energy_threshold: float = 0.005,
        max_seconds: float = 15.0,
    ) -> str:
        """Continuously monitor mic with adaptive noise floor until speech ends, then transcribe English."""
        import numpy as np
        import sounddevice as sd

        chunk_samples = int(sample_rate * 0.2)
        pre_roll: deque[Any] = deque(maxlen=4)
        recorded: list[Any] = []
        speaking = False
        hot_chunks = 0
        silent_chunks = 0
        noise_floor = 0.0015
        max_chunks = int(max_seconds / 0.2)

        with sd.InputStream(samplerate=sample_rate, channels=1, dtype="float32") as stream:
            while not stop_event.is_set():
                if not active_event.is_set() or pause_event.is_set():
                    speaking = False
                    hot_chunks = 0
                    recorded.clear()
                    pre_roll.clear()
                    time.sleep(0.15)
                    continue

                data, _ = stream.read(chunk_samples)
                mono = np.squeeze(data).copy()
                rms = float(np.sqrt(np.mean(mono * mono)))
                dyn_thresh = max(energy_threshold, min(noise_floor * 3.2, 0.025))

                if not speaking:
                    pre_roll.append(mono)
                    if rms >= dyn_thresh:
                        hot_chunks += 1
                        if hot_chunks >= 2:
                            speaking = True
                            recorded.extend(pre_roll)
                            silent_chunks = 0
                    else:
                        hot_chunks = 0
                        noise_floor = 0.9 * noise_floor + 0.1 * rms
                else:
                    recorded.append(mono)
                    if rms < dyn_thresh * 0.85:
                        silent_chunks += 1
                        if silent_chunks >= 5:  # ~1.0s silence -> utterance finished
                            break
                    else:
                        silent_chunks = 0
                    if len(recorded) >= max_chunks:
                        break

        if stop_event.is_set() or len(recorded) < 4:
            return ""

        wav_bytes = self._normalize_to_wav(np.concatenate(recorded), sample_rate=sample_rate)
        if not wav_bytes:
            return ""
        return self.transcribe_wav_bytes(wav_bytes, use_vad=True)

    def synthesize_wav(self, text: str, speed: float = 1.0, num_step: int = 16) -> bytes | None:
        """Generate Hinglish/English speech WAV bytes via OmniVoice GPU server."""
        if not text.strip():
            return None
        if not self.ensure_omnivoice():
            return None
        resp = httpx.post(
            f"{self.settings.omnivoice_url}/speak",
            json={"text": text, "speed": speed, "num_step": num_step},
            timeout=120.0,
        )
        resp.raise_for_status()
        return resp.content

    def speak(self, text: str) -> None:
        """Speak text aloud using OmniVoice GPU TTS (with fallback if unavailable)."""
        clean = text.strip()
        if not clean:
            return
        try:
            wav = self.synthesize_wav(clean)
            if wav:
                winsound.PlaySound(wav, winsound.SND_MEMORY)
                return
        except Exception:
            pass
        try:
            import pyttsx3

            eng = pyttsx3.init()
            eng.say(clean)
            eng.runAndWait()
        except Exception:
            pass
