"""Standalone local STT server using desktop Hex (Parakeet GPU) with faster-whisper base.en fallback."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import wave

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
import numpy as np
import soundfile as sf
import uvicorn

_CUDA_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "lib" / "ollama" / "cuda_v12"
if _CUDA_DIR.is_dir():
    try:
        os.add_dll_directory(str(_CUDA_DIR))
        os.environ["PATH"] = str(_CUDA_DIR) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass

DEFAULT_MODEL = os.environ.get("FREEFALL_STT_MODEL", "base.en")
DEFAULT_LANGUAGE = os.environ.get("FREEFALL_STT_LANG", "en")
INITIAL_PROMPT = os.environ.get(
    "FREEFALL_STT_PROMPT",
    "Freefall, Open Google Chrome, Open YouTube, Search Python tutorials, Open Notepad, Scroll down, Next tab.",
)

_model_lock = threading.RLock()
_model = None
_device = "hex-gpu"


def find_hex_cli() -> Path | None:
    """Locate the installed Hex CLI (`hex.com` / `hex.exe`) on this desktop."""
    env_bin = os.environ.get("FREEFALL_HEX_BIN")
    if env_bin and Path(env_bin).is_file():
        return Path(env_bin)
    versions_dir = Path(os.environ.get("APPDATA", "")) / "hex" / "versions"
    if versions_dir.is_dir():
        candidates = sorted(versions_dir.iterdir(), reverse=True)
        for ver in candidates:
            for name in ("hex.com", "hex.exe"):
                p = ver / name
                if p.is_file():
                    return p
    return None


HEX_BIN = find_hex_cli()


def decode_audio_16k(data: bytes) -> np.ndarray | None:
    try:
        audio, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
    except Exception:
        return None
    if audio.ndim == 2:
        audio = audio.mean(axis=1)
    if sr != 16000 and len(audio) > 0:
        n_out = max(1, int(round(len(audio) * 16000 / sr)))
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=n_out, endpoint=False)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)
    return np.ascontiguousarray(audio, dtype=np.float32)


def write_pcm16_wav(audio: np.ndarray, path: str) -> None:
    clipped = np.clip(audio, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm.tobytes())


def transcribe_via_hex(wav_path: str, language: str | None = None) -> tuple[bool, str]:
    """Transcribe a WAV file using the desktop's installed Hex Parakeet engine.

    Returns (handled, text). `handled=False` only when Hex is missing or errors
    unexpectedly so we can fall back to faster-whisper.
    """
    hex_cli = HEX_BIN or find_hex_cli()
    if hex_cli is None:
        return False, ""
    cmd = [str(hex_cli), "transcribe", wav_path, "--json"]
    if language:
        cmd += ["--language", language]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return False, ""

    raw = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    start_idx = raw.find("{")
    if start_idx >= 0:
        try:
            payload = json.loads(raw[start_idx:])
            if payload.get("status") == "transcript":
                return True, str(payload.get("text") or "").strip()
            if payload.get("code") == "no-speech":
                return True, ""
        except Exception:
            pass
    if proc.returncode == 4:
        return True, ""
    return False, ""


def _load_whisper(device: str, compute_type: str):
    from faster_whisper import WhisperModel

    try:
        return WhisperModel(DEFAULT_MODEL, device=device, compute_type=compute_type, local_files_only=True)
    except Exception:
        return WhisperModel(DEFAULT_MODEL, device=device, compute_type=compute_type)


def get_model():
    global _model, _device
    with _model_lock:
        if _model is None:
            try:
                import ctranslate2

                if ctranslate2.get_cuda_device_count() > 0:
                    _model = _load_whisper("cuda", "int8_float16")
                    _device = "cuda"
                    return _model
            except Exception:
                pass
            _model = _load_whisper("cpu", "int8")
            _device = "cpu"
        return _model


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not HEX_BIN:
        get_model()
    yield


app = FastAPI(title="Freefall Local STT (Hex + Whisper)", version="1.1.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    if HEX_BIN is not None:
        return {"status": "ok", "model": "hex:parakeet_unified_en", "device": "hex-gpu"}
    return {"status": "ok", "model": DEFAULT_MODEL, "device": _device}


@app.get("/v1/models")
def list_models() -> dict[str, object]:
    return {"object": "list", "data": [{"id": "whisper-1", "object": "model", "owned_by": "local"}]}


@app.post("/v1/audio/transcriptions")
async def transcribe(
    file: UploadFile = File(...),
    model: str = Form("whisper-1"),
    language: str | None = Form(None),
    prompt: str | None = Form(None),
) -> dict[str, object]:
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty audio upload")

    t0 = time.perf_counter()
    lang = language.strip().lower() if language and language.strip() else DEFAULT_LANGUAGE
    if lang in {"", "auto", "detect"}:
        lang = DEFAULT_LANGUAGE or None

    audio = decode_audio_16k(data)
    tmp_path = None
    try:
        suffix = Path(file.filename or "audio.wav").suffix or ".wav"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
        if audio is not None and audio.size > 0:
            # Always give Hex/Whisper a clean 16kHz mono PCM16 WAV file
            wav_path = tmp_path if suffix.lower() == ".wav" else tmp_path + ".wav"
            write_pcm16_wav(audio, wav_path)
            if wav_path != tmp_path:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                tmp_path = wav_path
            whisper_target: np.ndarray | str = audio
        else:
            Path(tmp_path).write_bytes(data)
            whisper_target = tmp_path

        def _run_stt():
            with _model_lock:
                ok, hex_text = transcribe_via_hex(tmp_path, lang)
                if ok:
                    return hex_text, lang or "en", "hex:parakeet_unified_en"
                stt_model = get_model()
                segments, info = stt_model.transcribe(
                    whisper_target,
                    language=lang,
                    initial_prompt=prompt or INITIAL_PROMPT,
                    vad_filter=True,
                    beam_size=1,
                )
                txt = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
                return txt, getattr(info, "language", lang or "en"), model

        text, detected_lang, used_model = await asyncio.to_thread(_run_stt)
        return {
            "text": text,
            "model": used_model,
            "language": detected_lang,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1),
        }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Local STT server for Freefall (Hex + Whisper)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8178)
    args = parser.parse_args()
    if not HEX_BIN:
        get_model()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", log_config=None)


if __name__ == "__main__":
    main()
