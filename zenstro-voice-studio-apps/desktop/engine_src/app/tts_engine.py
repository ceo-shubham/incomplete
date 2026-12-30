"""GPU-accelerated OmniVoice TTS engine, caching, and batch job runner."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from app.audio_utils import (
    decode_audio_to_mono_16k,
    export_audio_file,
    pcm_to_wav_bytes,
    read_wav_bytes,
    stitch_audio_segments,
    wav_bytes_duration,
)

logger = logging.getLogger("zenstro.tts")

MAX_CACHE_FILES = 400

VOICE_DESIGN_OPTIONS: dict[str, list[str]] = {
    "gender": ["Auto", "Male", "Female"],
    "age": ["Auto", "Child", "Teenager", "Young Adult", "Middle-aged", "Elderly"],
    "pitch": [
        "Auto",
        "Very Low Pitch",
        "Low Pitch",
        "Moderate Pitch",
        "High Pitch",
        "Very High Pitch",
    ],
    "style": ["Default", "Whisper"],
    "accent": [
        "Auto",
        "Indian Accent",
        "American Accent",
        "British Accent",
        "Australian Accent",
        "Canadian Accent",
        "Chinese Accent",
        "Japanese Accent",
        "Korean Accent",
        "Portuguese Accent",
        "Russian Accent",
    ],
}

POPULAR_LANGUAGES = [
    "Auto",
    "English",
    "Hindi",
    "Bengali",
    "Tamil",
    "Telugu",
    "Marathi",
    "Gujarati",
    "Punjabi",
    "Urdu",
    "Spanish",
    "French",
    "German",
    "Japanese",
    "Chinese",
]


@dataclass
class SynthesisParams:
    """Normalized parameters controlling a single TTS synthesis call."""

    mode: str = "design"  # design | clone | auto
    language: str = "Auto"
    gender: str = "Auto"
    age: str = "Auto"
    pitch: str = "Auto"
    style: str = "Default"
    accent: str = "Auto"
    voice_id: Optional[str] = None
    ref_text: Optional[str] = None
    speed: float = 0.85
    num_step: int = 16
    guidance_scale: float = 2.0
    denoise: bool = True
    normalize_text: bool = False

    def build_instruct(self) -> Optional[str]:
        """Compile structured voice design attributes into OmniVoice instruct."""
        if self.mode != "design":
            return None
        parts: list[str] = []
        for raw in (self.gender, self.age, self.pitch):
            if raw and raw != "Auto":
                parts.append(raw.lower())
        if self.style and self.style not in ("Auto", "Default"):
            parts.append(self.style.lower())
        if self.accent and self.accent != "Auto":
            parts.append(self.accent.lower())
        return ", ".join(parts) if parts else None

    def normalized_language(self) -> Optional[str]:
        if not self.language or self.language.strip().lower() == "auto":
            return None
        return self.language.strip()


@dataclass
class LineResult:
    """Result payload for a synthesized text line or span."""

    wav_bytes: bytes
    sample_rate: int
    duration_s: float
    latency_s: float
    rtf: float
    cache_hit: bool
    device: str


@dataclass
class ExportJob:
    """Tracks background full-script synthesis and audio export progress."""

    job_id: str
    title: str
    total_lines: int
    export_format: str
    gap_ms: int
    status: str = "queued"  # queued | running | done | cancelled | error
    completed_lines: int = 0
    current_line_text: str = ""
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    export_id: Optional[str] = None
    export_filename: Optional[str] = None
    duration_s: float = 0.0
    error: Optional[str] = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict[str, Any]:
        elapsed_s = 0.0
        if self.started_at is not None:
            end = self.finished_at if self.finished_at is not None else time.perf_counter()
            elapsed_s = round(max(0.0, end - self.started_at), 2)
        return {
            "job_id": self.job_id,
            "title": self.title,
            "status": self.status,
            "completed_lines": self.completed_lines,
            "total_lines": self.total_lines,
            "current_line_text": self.current_line_text,
            "export_format": self.export_format,
            "gap_ms": self.gap_ms,
            "elapsed_s": elapsed_s,
            "export_id": self.export_id,
            "export_filename": self.export_filename,
            "export_url": f"/api/exports/{self.export_id}" if self.export_id else None,
            "duration_s": round(self.duration_s, 2),
            "error": self.error,
            "created_at": self.created_at,
        }


class OmniVoiceService:
    """Thread-safe GPU synthesis service wrapping OmniVoice."""

    def __init__(
        self,
        data_dir: Path,
        model_id: str = "k2-fsa/OmniVoice",
        device_override: Optional[str] = None,
        auto_load: bool = True,
        model_loader: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.cache_dir = self.data_dir / "cache"
        self.voices_dir = self.data_dir / "voices"
        self.exports_dir = self.data_dir / "exports"
        for d in (self.cache_dir, self.voices_dir, self.exports_dir):
            d.mkdir(parents=True, exist_ok=True)

        self.model_id = model_id
        self.device_override = device_override or os.getenv("OMNIVOICE_DEVICE")
        self._model_loader = model_loader

        self._model: Any = None
        self._load_lock = threading.Lock()
        self._gpu_lock = threading.Lock()
        self._jobs_lock = threading.Lock()
        self._clone_prompts: dict[str, Any] = {}
        self._jobs: dict[str, ExportJob] = {}

        self.status: str = "initializing" if auto_load else "idle"
        self.error: Optional[str] = None
        self.device_used: str = "pending"
        self.device_name: str = "Detecting GPU..."
        self.dtype_name: str = "float16"
        self.load_time_s: Optional[float] = None
        self.last_rtf: Optional[float] = None
        self.active_task: Optional[str] = None

        if auto_load:
            self.start_background_load()

    def start_background_load(self) -> None:
        """Load OmniVoice weights onto CUDA asynchronously so UI starts immediately."""
        thread = threading.Thread(target=self._ensure_model_loaded, daemon=True)
        thread.start()

    def _ensure_model_loaded(self) -> Any:
        if self._model is not None:
            return self._model

        with self._load_lock:
            if self._model is not None:
                return self._model

            self.status = "loading"
            self.error = None
            t0 = time.perf_counter()
            try:
                if self._model_loader is not None:
                    model = self._model_loader()
                    self.device_used = getattr(model, "device_name", "mock")
                    self.device_name = getattr(model, "device_label", "Test Device")
                    self.dtype_name = "float32"
                else:
                    import torch
                    from omnivoice import OmniVoice

                    has_cuda = torch.cuda.is_available()
                    target_device = self.device_override or (
                        "cuda:0" if has_cuda else "cpu"
                    )
                    use_cuda = target_device.startswith("cuda") and has_cuda
                    dtype = torch.float16 if use_cuda else torch.float32

                    self.device_used = target_device
                    self.dtype_name = "float16" if use_cuda else "float32"
                    self.device_name = (
                        torch.cuda.get_device_name(0)
                        if use_cuda
                        else "CPU (CUDA unavailable)"
                    )

                    logger.info(
                        "Loading OmniVoice (%s) on %s (%s)...",
                        self.model_id,
                        target_device,
                        self.dtype_name,
                    )
                    model = OmniVoice.from_pretrained(
                        self.model_id,
                        device_map=target_device,
                        dtype=dtype,
                        load_asr=False,
                    )

                self._model = model
                self.load_time_s = round(time.perf_counter() - t0, 2)
                self.status = "ready"
                logger.info("OmniVoice ready in %.2fs", self.load_time_s)
                return self._model
            except Exception as exc:
                self.status = "error"
                self.error = f"{type(exc).__name__}: {exc}"
                logger.exception("Failed to load OmniVoice")
                raise

    def get_health(self) -> dict[str, Any]:
        """Return model readiness, GPU VRAM telemetry, and cache stats."""
        vram_alloc_mb = 0.0
        vram_reserved_mb = 0.0
        vram_total_mb = 0.0
        cuda_available = False

        try:
            import torch

            cuda_available = torch.cuda.is_available()
            if cuda_available:
                if self.device_name == "Detecting GPU...":
                    self.device_name = torch.cuda.get_device_name(0)
                vram_alloc_mb = round(torch.cuda.memory_allocated(0) / (1024 * 1024), 1)
                vram_reserved_mb = round(
                    torch.cuda.memory_reserved(0) / (1024 * 1024), 1
                )
                vram_total_mb = round(
                    torch.cuda.get_device_properties(0).total_memory / (1024 * 1024), 1
                )
        except Exception:
            pass

        cache_files = list(self.cache_dir.glob("*.wav"))
        return {
            "status": self.status,
            "ready": self._model is not None and self.status in ("ready", "synthesizing"),
            "error": self.error,
            "active_task": self.active_task,
            "model_id": self.model_id,
            "cuda_available": cuda_available,
            "device": self.device_used,
            "device_name": self.device_name,
            "dtype": self.dtype_name,
            "vram_allocated_mb": vram_alloc_mb,
            "vram_reserved_mb": vram_reserved_mb,
            "vram_total_mb": vram_total_mb,
            "load_time_s": self.load_time_s,
            "last_rtf": self.last_rtf,
            "cached_segments": len(cache_files),
        }

    def get_languages(self) -> list[str]:
        """Return ordered OmniVoice supported language display names."""
        try:
            from omnivoice.utils.lang_map import LANG_NAMES, lang_display_name

            all_langs = sorted(lang_display_name(n) for n in LANG_NAMES)
        except Exception:
            all_langs = ["English", "Hindi"]

        seen = set()
        ordered: list[str] = []
        for item in POPULAR_LANGUAGES + all_langs:
            if item not in seen:
                seen.add(item)
                ordered.append(item)
        return ordered

    def list_voices(self) -> list[dict[str, Any]]:
        """List saved reference voice profiles for cloning."""
        voices: list[dict[str, Any]] = []
        for meta_path in sorted(
            self.voices_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        ):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                audio_path = self.voices_dir / meta.get("audio_filename", "")
                if audio_path.exists():
                    voices.append(meta)
            except Exception:
                continue
        return voices

    def _get_voice_record(self, voice_id: str) -> tuple[dict[str, Any], Path]:
        safe_id = Path(voice_id).name
        meta_path = self.voices_dir / f"{safe_id}.json"
        if not meta_path.exists():
            raise ValueError(f"Saved voice profile '{voice_id}' was not found.")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        audio_path = self.voices_dir / meta["audio_filename"]
        if not audio_path.exists():
            raise ValueError(f"Reference audio missing for voice '{voice_id}'.")
        return meta, audio_path

    def save_voice_profile(
        self,
        name: str,
        audio_bytes: bytes,
        original_filename: str,
        ref_text: Optional[str] = None,
        auto_transcribe: bool = True,
    ) -> dict[str, Any]:
        """Persist an uploaded reference audio sample and optionally transcribe it."""
        if not audio_bytes:
            raise ValueError("Reference audio file is empty.")

        ext = Path(original_filename or "voice.wav").suffix.lower()
        if ext not in {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm"}:
            raise ValueError(f"Unsupported reference audio format '{ext}'.")

        voice_id = f"v_{uuid.uuid4().hex[:10]}"
        audio_filename = f"{voice_id}{ext}"
        audio_path = self.voices_dir / audio_filename
        audio_path.write_bytes(audio_bytes)
        audio_sha = hashlib.sha256(audio_bytes).hexdigest()

        clean_ref_text = (ref_text or "").strip() or None
        model = self._ensure_model_loaded()

        if clean_ref_text is None and auto_transcribe:
            with self._gpu_lock:
                self._ensure_asr_loaded_safely(model)
                prompt = model.create_voice_clone_prompt(
                    ref_audio=str(audio_path),
                    ref_text=None,
                    preprocess_prompt=True,
                )
                clean_ref_text = prompt.ref_text
                self._clone_prompts[f"{voice_id}:{audio_sha}:{clean_ref_text}"] = prompt
        else:
            with self._gpu_lock:
                prompt = model.create_voice_clone_prompt(
                    ref_audio=str(audio_path),
                    ref_text=clean_ref_text,
                    preprocess_prompt=True,
                )
                clean_ref_text = prompt.ref_text
                self._clone_prompts[f"{voice_id}:{audio_sha}:{clean_ref_text}"] = prompt

        clean_name = (name or "").strip() or Path(original_filename).stem
        record = {
            "voice_id": voice_id,
            "name": clean_name[:80],
            "audio_filename": audio_filename,
            "audio_sha256": audio_sha,
            "ref_text": clean_ref_text or "",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        (self.voices_dir / f"{voice_id}.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8"
        )
        return record

    def delete_voice_profile(self, voice_id: str) -> None:
        safe_id = Path(voice_id).name
        meta_path = self.voices_dir / f"{safe_id}.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                audio_path = self.voices_dir / meta.get("audio_filename", "")
                if audio_path.exists():
                    audio_path.unlink()
            finally:
                meta_path.unlink(missing_ok=True)
        for key in [k for k in self._clone_prompts if k.startswith(f"{safe_id}:")]:
            self._clone_prompts.pop(key, None)

    def _ensure_asr_loaded_safely(self, model: Any) -> None:
        """Load Whisper ASR on GPU only when ample free VRAM exists, else CPU."""
        if getattr(model, "_asr_pipe", None) is not None:
            return
        if not hasattr(model, "load_asr_model"):
            return
        asr_device = "cpu"
        try:
            import torch

            if torch.cuda.is_available():
                free_bytes, _total_bytes = torch.cuda.mem_get_info(0)
                if free_bytes > 1.8 * (1024**3):
                    asr_device = "cuda:0"
        except Exception:
            asr_device = "cpu"
        logger.info("Loading Whisper ASR on %s for transcription...", asr_device)
        model.load_asr_model(device=asr_device)

    def transcribe_audio(
        self,
        audio_bytes: bytes,
        filename: str = "mic.wav",
        language: Optional[str] = None,
    ) -> dict[str, Any]:
        """Transcribe spoken microphone or uploaded audio into text via Whisper."""
        wav = decode_audio_to_mono_16k(audio_bytes, filename=filename)
        duration_s = round(float(wav.size / 16000.0), 2)
        if wav.size < 1600:
            return {"text": "", "silent": True, "duration_s": duration_s, "latency_s": 0.0}

        rms = float(np.sqrt(np.mean(wav**2)))
        if rms < 0.0025:
            return {"text": "", "silent": True, "duration_s": duration_s, "latency_s": 0.0}

        model = self._ensure_model_loaded()
        lang_arg = (
            language.strip().lower()
            if language and language.strip().lower() != "auto"
            else None
        )

        with self._gpu_lock:
            prev_status = self.status
            self.status = "synthesizing"
            self.active_task = "Speech-to-Text"
            t0 = time.perf_counter()
            try:
                self._ensure_asr_loaded_safely(model)
                asr_pipe = getattr(model, "_asr_pipe", None)
                if asr_pipe is not None:
                    pipe_kwargs: dict[str, Any] = {"return_timestamps": True}
                    if lang_arg:
                        pipe_kwargs["generate_kwargs"] = {
                            "language": lang_arg,
                            "task": "transcribe",
                        }
                    out = asr_pipe({"array": wav, "sampling_rate": 16000}, **pipe_kwargs)
                    text = (out.get("text") or "").strip()
                else:
                    text = str(model.transcribe((wav, 16000))).strip()
            finally:
                self.status = "ready" if prev_status != "error" else "error"
                self.active_task = None

        latency_s = round(time.perf_counter() - t0, 3)
        return {
            "text": text,
            "silent": not bool(text),
            "duration_s": duration_s,
            "latency_s": latency_s,
        }

    def _cache_key(
        self,
        text: str,
        params: SynthesisParams,
        voice_sha: Optional[str],
        effective_ref_text: Optional[str],
    ) -> str:
        payload = {
            "text": text.strip(),
            "mode": params.mode,
            "language": params.normalized_language() or "Auto",
            "instruct": params.build_instruct() or "",
            "voice_sha": voice_sha or "",
            "ref_text": effective_ref_text or "",
            "speed": round(float(params.speed), 3),
            "num_step": int(params.num_step),
            "guidance_scale": round(float(params.guidance_scale), 2),
            "denoise": bool(params.denoise),
            "normalize_text": bool(params.normalize_text),
        }
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        return digest

    def _prune_cache_if_needed(self) -> None:
        wavs = sorted(self.cache_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime)
        excess = len(wavs) - MAX_CACHE_FILES
        for old in wavs[: max(0, excess)]:
            old.unlink(missing_ok=True)

    def synthesize_line(self, text: str, params: SynthesisParams) -> LineResult:
        """Synthesize a single line or arbitrary selected text span."""
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("Selected text is empty.")

        model = self._ensure_model_loaded()
        sample_rate = int(getattr(model, "sampling_rate", 24000) or 24000)

        voice_meta: Optional[dict[str, Any]] = None
        voice_path: Optional[Path] = None
        voice_sha: Optional[str] = None
        effective_ref_text: Optional[str] = (params.ref_text or "").strip() or None

        if params.mode == "clone":
            if not params.voice_id:
                raise ValueError(
                    "Voice Clone mode requires selecting or uploading a reference voice."
                )
            voice_meta, voice_path = self._get_voice_record(params.voice_id)
            voice_sha = voice_meta.get("audio_sha256")
            if effective_ref_text is None:
                effective_ref_text = (voice_meta.get("ref_text") or "").strip() or None

        key = self._cache_key(clean_text, params, voice_sha, effective_ref_text)
        cache_path = self.cache_dir / f"{key}.wav"
        if cache_path.exists():
            wav_bytes = cache_path.read_bytes()
            cache_path.touch()
            duration_s = wav_bytes_duration(wav_bytes)
            return LineResult(
                wav_bytes=wav_bytes,
                sample_rate=sample_rate,
                duration_s=duration_s,
                latency_s=0.0,
                rtf=0.0,
                cache_hit=True,
                device=self.device_used,
            )

        from omnivoice import OmniVoiceGenerationConfig

        gen_config = OmniVoiceGenerationConfig(
            num_step=max(4, min(64, int(params.num_step))),
            guidance_scale=max(0.0, min(5.0, float(params.guidance_scale))),
            denoise=bool(params.denoise),
            preprocess_prompt=True,
            postprocess_output=True,
        )

        kw: dict[str, Any] = {
            "text": clean_text,
            "language": params.normalized_language(),
            "speed": max(0.5, min(1.8, float(params.speed))),
            "generation_config": gen_config,
            "normalize_text": bool(params.normalize_text),
        }

        instruct = params.build_instruct()
        if instruct:
            kw["instruct"] = instruct

        with self._gpu_lock:
            prev_status = self.status
            self.status = "synthesizing"
            self.active_task = clean_text[:64]
            t0 = time.perf_counter()
            try:
                if params.mode == "clone" and voice_meta is not None and voice_path is not None:
                    prompt_key = (
                        f"{voice_meta['voice_id']}:{voice_sha}:{effective_ref_text or ''}"
                    )
                    prompt = self._clone_prompts.get(prompt_key)
                    if prompt is None:
                        if effective_ref_text is None:
                            self._ensure_asr_loaded_safely(model)
                        prompt = model.create_voice_clone_prompt(
                            ref_audio=str(voice_path),
                            ref_text=effective_ref_text,
                            preprocess_prompt=True,
                        )
                        self._clone_prompts[prompt_key] = prompt
                    kw["voice_clone_prompt"] = prompt

                audios = model.generate(**kw)
            finally:
                self.status = "ready" if prev_status != "error" else "error"
                self.active_task = None

        latency_s = time.perf_counter() - t0
        wav_bytes = pcm_to_wav_bytes(audios[0], sample_rate)
        duration_s = wav_bytes_duration(wav_bytes)
        rtf = round(latency_s / duration_s, 3) if duration_s > 0 else 0.0
        self.last_rtf = rtf

        cache_path.write_bytes(wav_bytes)
        self._prune_cache_if_needed()

        return LineResult(
            wav_bytes=wav_bytes,
            sample_rate=sample_rate,
            duration_s=duration_s,
            latency_s=round(latency_s, 3),
            rtf=rtf,
            cache_hit=False,
            device=self.device_used,
        )

    def start_full_export_job(
        self,
        lines: list[str],
        params: SynthesisParams,
        gap_ms: int = 250,
        export_format: str = "wav",
        title: str = "Zenstro Audio Export",
    ) -> ExportJob:
        """Queue a background batch job synthesizing all lines and stitching an export."""
        clean_lines = [line.strip() for line in lines if line and line.strip()]
        if not clean_lines:
            raise ValueError("No non-empty lines to convert.")

        fmt = export_format.lower().strip()
        if fmt not in {"wav", "mp3"}:
            raise ValueError("Export format must be 'wav' or 'mp3'.")

        job = ExportJob(
            job_id=f"job_{uuid.uuid4().hex[:10]}",
            title=(title or "Zenstro Audio Export").strip()[:100],
            total_lines=len(clean_lines),
            export_format=fmt,
            gap_ms=max(0, min(2000, int(gap_ms))),
        )
        with self._jobs_lock:
            self._jobs[job.job_id] = job

        worker = threading.Thread(
            target=self._run_export_job,
            args=(job, clean_lines, params),
            daemon=True,
        )
        worker.start()
        return job

    def _run_export_job(
        self, job: ExportJob, lines: list[str], params: SynthesisParams
    ) -> None:
        job.status = "running"
        job.started_at = time.perf_counter()
        segments: list[np.ndarray] = []
        sample_rate = 24000

        try:
            for idx, line_text in enumerate(lines, start=1):
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    job.finished_at = time.perf_counter()
                    return
                job.current_line_text = line_text[:100]
                res = self.synthesize_line(line_text, params)
                sample_rate = res.sample_rate
                waveform, _ = read_wav_bytes(res.wav_bytes)
                segments.append(waveform)
                job.completed_lines = idx

            if job.cancel_event.is_set():
                job.status = "cancelled"
                job.finished_at = time.perf_counter()
                return

            combined = stitch_audio_segments(
                segments, sample_rate=sample_rate, gap_ms=job.gap_ms
            )
            export_id = f"exp_{uuid.uuid4().hex[:10]}"
            export_filename = f"{export_id}.{job.export_format}"
            dest_path = self.exports_dir / export_filename
            export_audio_file(combined, sample_rate, dest_path, fmt=job.export_format)

            duration_s = float(len(combined) / sample_rate)
            meta = {
                "export_id": export_id,
                "title": job.title,
                "filename": export_filename,
                "format": job.export_format,
                "lines_count": len(lines),
                "duration_s": round(duration_s, 2),
                "sample_rate": sample_rate,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "mode": params.mode,
                "language": params.language,
            }
            (self.exports_dir / f"{export_id}.json").write_text(
                json.dumps(meta, indent=2), encoding="utf-8"
            )

            job.export_id = export_id
            job.export_filename = export_filename
            job.duration_s = duration_s
            job.status = "done"
            job.finished_at = time.perf_counter()
        except Exception as exc:
            logger.exception("Full export job %s failed", job.job_id)
            job.status = "error"
            job.error = f"{type(exc).__name__}: {exc}"
            job.finished_at = time.perf_counter()

    def get_job(self, job_id: str) -> Optional[ExportJob]:
        with self._jobs_lock:
            return self._jobs.get(job_id)

    def cancel_job(self, job_id: str) -> bool:
        with self._jobs_lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            job.cancel_event.set()
            return True

    def list_exports(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for meta_path in sorted(
            self.exports_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        ):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                audio_path = self.exports_dir / meta["filename"]
                if audio_path.exists():
                    meta["size_bytes"] = audio_path.stat().st_size
                    meta["url"] = f"/api/exports/{meta['export_id']}"
                    items.append(meta)
            except Exception:
                continue
        return items

    def resolve_export_path(self, export_id: str) -> tuple[Path, str]:
        safe_id = Path(export_id).name
        meta_path = self.exports_dir / f"{safe_id}.json"
        if not meta_path.exists():
            raise FileNotFoundError(f"Export '{export_id}' not found.")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        audio_path = self.exports_dir / meta["filename"]
        if not audio_path.exists():
            raise FileNotFoundError(f"Export audio file '{meta['filename']}' missing.")
        return audio_path, meta.get("format", "wav")

    def delete_export(self, export_id: str) -> None:
        safe_id = Path(export_id).name
        meta_path = self.exports_dir / f"{safe_id}.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                audio_path = self.exports_dir / meta.get("filename", "")
                if audio_path.exists():
                    audio_path.unlink()
            finally:
                meta_path.unlink(missing_ok=True)
