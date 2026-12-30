"""VoiceStudio + Offline Local TTS/STT Bridge (zero cloud APIs).

Primary engine: pre-installed VoiceStudio CLI / local HTTP backend (port 3900).
Offline fallbacks:
  - TTS: Windows SAPI5 via pyttsx3
  - STT: Local faster-whisper (CTranslate2) inside d:\\Aru\\models\\whisper
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from aru.config import AruConfig, EXPORTS_DIR, WHISPER_MODELS_DIR


class VoiceStudioBridge:
    """Unified local speech synthesis, voice cloning access, and transcription."""

    def __init__(self, config: AruConfig) -> None:
        self.config = config
        self.base_url = config.voicestudio_url.rstrip("/")
        self._whisper_model: Any = None

    def is_running(self, check_cli: bool = False) -> bool:
        try:
            resp = httpx.get(f"{self.base_url}/health", timeout=0.4)
            if resp.status_code < 500:
                return True
        except Exception:
            pass
        if check_cli and self.config.voicestudio_bin:
            try:
                proc = subprocess.run(
                    [self.config.voicestudio_bin, "status", "--json"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    data = json.loads(proc.stdout)
                    return bool(data.get("running"))
            except Exception:
                pass
        return False

    def launch_app(self) -> dict[str, Any]:
        if self.is_running():
            return {"ok": True, "already_running": True}
        if not self.config.voicestudio_app:
            return {"ok": False, "error": "VoiceStudio executable not found on system."}
        try:
            subprocess.Popen([self.config.voicestudio_app], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "launched": True, "message": "VoiceStudio desktop app launched."}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}

    def list_voices(self) -> dict[str, Any]:
        if self.config.voicestudio_bin and self.is_running():
            try:
                proc = subprocess.run(
                    [self.config.voicestudio_bin, "--json", "voices", "list"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    return {"ok": True, "backend": "voicestudio", "voices": json.loads(proc.stdout)}
            except Exception as exc:
                return {"ok": False, "backend": "voicestudio", "error": str(exc)}

        # Fallback: Windows SAPI5 voices
        try:
            import pyttsx3

            engine = pyttsx3.init()
            voices = [{"id": v.id, "name": v.name} for v in engine.getProperty("voices")]
            return {"ok": True, "backend": "sapi5_offline", "voices": voices}
        except Exception as exc:
            return {"ok": False, "backend": "none", "voices": [], "error": str(exc)}

    def speak(self, text: str, voice: str = "", output_wav: Path | None = None, play_audio: bool = True) -> dict[str, Any]:
        clean = text.strip()
        if not clean:
            return {"ok": False, "error": "Empty text"}

        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        out_path = output_wav or (EXPORTS_DIR / f"aru_voice_{int(time.time())}.wav")

        # Try VoiceStudio first if running and voice is provided (or first saved voice)
        if self.config.voicestudio_bin and self.is_running():
            chosen_voice = voice
            if not chosen_voice:
                v_res = self.list_voices()
                items = v_res.get("voices")
                if isinstance(items, list) and items:
                    first = items[0]
                    chosen_voice = first.get("id") or first.get("name") or ""
                elif isinstance(items, dict) and items.get("items"):
                    first = items["items"][0]
                    chosen_voice = first.get("id") or first.get("name") or ""
            if chosen_voice:
                try:
                    proc = subprocess.run(
                        [
                            self.config.voicestudio_bin,
                            "--json",
                            "speak",
                            "--voice",
                            str(chosen_voice),
                            "-o",
                            str(out_path),
                            "--overwrite",
                            clean,
                        ],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    if proc.returncode == 0 and out_path.exists():
                        if play_audio:
                            self._play_wav(out_path)
                        return {"ok": True, "backend": "voicestudio", "audio_path": str(out_path), "voice": chosen_voice}
                except Exception:
                    pass

        # Offline fallback: Windows SAPI5 via pyttsx3
        try:
            import pyttsx3

            engine = pyttsx3.init()
            engine.setProperty("rate", 178)
            engine.save_to_file(clean, str(out_path))
            engine.runAndWait()
            if play_audio and out_path.exists():
                self._play_wav(out_path)
            return {"ok": True, "backend": "sapi5_offline", "audio_path": str(out_path)}
        except Exception as exc:
            return {"ok": False, "backend": "none", "error": str(exc)}

    def _play_wav(self, wav_path: Path) -> None:
        try:
            import winsound

            winsound.PlaySound(str(wav_path), winsound.SND_FILENAME | winsound.SND_ASYNC)
        except Exception:
            pass

    def _load_whisper(self, allow_download: bool = False) -> Any:
        if self._whisper_model is not None:
            return self._whisper_model
        from faster_whisper import WhisperModel

        WHISPER_MODELS_DIR.mkdir(parents=True, exist_ok=True)
        has_local = any(WHISPER_MODELS_DIR.iterdir())
        if not has_local and not allow_download:
            return None
        self._whisper_model = WhisperModel(
            self.config.whisper_model_size,
            device="auto",
            compute_type="int8",
            download_root=str(WHISPER_MODELS_DIR),
        )
        return self._whisper_model

    def warmup_whisper(self) -> dict[str, Any]:
        """Download local faster-whisper model into d:\\Aru\\models\\whisper."""
        try:
            model = self._load_whisper(allow_download=True)
            return {
                "ok": model is not None,
                "model_size": self.config.whisper_model_size,
                "cache_dir": str(WHISPER_MODELS_DIR),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def transcribe(self, audio_path: Path, allow_download: bool = True) -> dict[str, Any]:
        audio_path = Path(audio_path)
        if not audio_path.exists():
            return {"ok": False, "error": f"Audio file not found: {audio_path}"}

        if self.config.voicestudio_bin and self.is_running():
            try:
                proc = subprocess.run(
                    [self.config.voicestudio_bin, "--json", "transcribe", "--format", "json", str(audio_path)],
                    capture_output=True,
                    text=True,
                    timeout=90,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    data = json.loads(proc.stdout)
                    text = data.get("text", "") if isinstance(data, dict) else str(data)
                    if text:
                        return {"ok": True, "backend": "voicestudio", "text": text.strip()}
            except Exception:
                pass

        try:
            model = self._load_whisper(allow_download=allow_download)
            if model is None:
                return {"ok": False, "error": "Local Whisper model not downloaded yet. Run warmup_whisper first."}
            segments, info = model.transcribe(str(audio_path), beam_size=3)
            transcript = " ".join(seg.text.strip() for seg in segments).strip()
            return {
                "ok": True,
                "backend": "faster_whisper",
                "language": getattr(info, "language", "unknown"),
                "text": transcript,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def record_mic_wav(self, seconds: float = 5.0, sample_rate: int = 16000) -> dict[str, Any]:
        try:
            import sounddevice as sd
            import soundfile as sf

            EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            out_wav = EXPORTS_DIR / f"mic_capture_{int(time.time())}.wav"
            frames = int(seconds * sample_rate)
            recording = sd.rec(frames, samplerate=sample_rate, channels=1, dtype="float32")
            sd.wait()
            sf.write(str(out_wav), recording, sample_rate)
            return {"ok": True, "audio_path": str(out_wav), "seconds": seconds}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def status(self) -> dict[str, Any]:
        whisper_cached = WHISPER_MODELS_DIR.exists() and any(WHISPER_MODELS_DIR.iterdir())
        return {
            "voicestudio_cli": self.config.voicestudio_bin,
            "voicestudio_running": self.is_running(),
            "offline_tts": "pyttsx3 (SAPI5)",
            "faster_whisper_cached": whisper_cached,
            "whisper_model": self.config.whisper_model_size,
        }
