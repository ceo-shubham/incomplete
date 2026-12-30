"""Audio encoding, stitching, and WAV/MP3 export utilities."""

from __future__ import annotations

import io
import shutil
import subprocess
from pathlib import Path
from typing import Sequence

import numpy as np
import soundfile as sf


def pcm_to_wav_bytes(audio: np.ndarray, sample_rate: int) -> bytes:
    """Serialize a 1-D float waveform into 16-bit PCM WAV bytes."""
    mono = np.asarray(audio, dtype=np.float32).squeeze()
    if mono.ndim != 1 or mono.size == 0:
        raise ValueError("Generated audio waveform is empty.")
    mono = np.clip(mono, -1.0, 1.0)
    buffer = io.BytesIO()
    sf.write(buffer, mono, sample_rate, format="WAV", subtype="PCM_16")
    return buffer.getvalue()


def wav_bytes_duration(wav_bytes: bytes) -> float:
    """Measure audio duration in seconds from WAV bytes."""
    with sf.SoundFile(io.BytesIO(wav_bytes)) as handle:
        if handle.samplerate <= 0:
            return 0.0
        return float(len(handle) / handle.samplerate)


def read_wav_bytes(wav_bytes: bytes) -> tuple[np.ndarray, int]:
    """Decode WAV bytes into a float32 mono waveform and sample rate."""
    data, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32", always_2d=False)
    mono = np.asarray(data, dtype=np.float32)
    if mono.ndim > 1:
        mono = np.mean(mono, axis=1)
    return mono, int(sr)


def stitch_audio_segments(
    segments: Sequence[np.ndarray],
    sample_rate: int,
    gap_ms: int = 250,
) -> np.ndarray:
    """Concatenate synthesized line waveforms with natural silence pauses."""
    valid = [np.asarray(seg, dtype=np.float32).squeeze() for seg in segments if seg is not None and np.asarray(seg).size > 0]
    if not valid:
        raise ValueError("No audio segments available to export.")

    gap_samples = max(0, int(sample_rate * max(0, gap_ms) / 1000.0))
    gap = np.zeros(gap_samples, dtype=np.float32) if gap_samples > 0 else None

    pieces: list[np.ndarray] = []
    for idx, seg in enumerate(valid):
        if idx > 0 and gap is not None:
            pieces.append(gap)
        pieces.append(seg)

    combined = np.concatenate(pieces).astype(np.float32)
    peak = float(np.max(np.abs(combined)))
    if peak > 0.98:
        combined = combined * (0.98 / peak)
    return combined


def export_audio_file(
    audio: np.ndarray,
    sample_rate: int,
    dest_path: Path,
    fmt: str = "wav",
) -> Path:
    """Write combined audio to disk as WAV or MP3 (via ffmpeg)."""
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    normalized_fmt = fmt.lower().strip()
    wav_bytes = pcm_to_wav_bytes(audio, sample_rate)

    if normalized_fmt == "wav":
        dest_path.write_bytes(wav_bytes)
        return dest_path

    if normalized_fmt == "mp3":
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError(
                "ffmpeg was not found on PATH; cannot encode MP3. Choose WAV export instead."
            )
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-f",
                "wav",
                "-i",
                "pipe:0",
                "-codec:a",
                "libmp3lame",
                "-b:a",
                "192k",
                str(dest_path),
            ],
            input=wav_bytes,
            capture_output=True,
            check=False,
        )
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace")[-400:]
            raise RuntimeError(f"ffmpeg MP3 encoding failed: {err}")
        return dest_path

    raise ValueError(f"Unsupported export format '{fmt}'. Expected 'wav' or 'mp3'.")


def decode_audio_to_mono_16k(
    audio_bytes: bytes, filename: str = "audio.wav"
) -> np.ndarray:
    """Decode WAV/MP3/WebM/M4A/OGG/FLAC bytes into a 16 kHz mono float32 array."""
    if not audio_bytes:
        raise ValueError("Audio input is empty.")

    try:
        data, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=False)
        mono = np.asarray(data, dtype=np.float32)
        if mono.ndim > 1:
            mono = np.mean(mono, axis=1)
        if int(sr) == 16000 and mono.size > 0:
            return mono
    except Exception:
        pass

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                "pipe:0",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "f32le",
                "pipe:1",
            ],
            input=audio_bytes,
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            return np.frombuffer(proc.stdout, dtype=np.float32).copy()

    # Fallback resampling if soundfile decoded at a different sample rate without ffmpeg
    data, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32", always_2d=False)
    mono = np.asarray(data, dtype=np.float32)
    if mono.ndim > 1:
        mono = np.mean(mono, axis=1)
    if int(sr) != 16000 and mono.size > 0:
        from scipy.signal import resample_poly
        from math import gcd

        g = gcd(16000, int(sr))
        mono = resample_poly(mono, 16000 // g, int(sr) // g).astype(np.float32)
    return mono
