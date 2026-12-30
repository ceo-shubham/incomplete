"""Local OpenAI-compatible Whisper speech-to-text server bound to 127.0.0.1:8178."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import io
import os
import tempfile
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from faster_whisper import WhisperModel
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

DEFAULT_MODEL = os.environ.get("SKYDIVE_STT_MODEL", "base")
DEFAULT_LANGUAGE = os.environ.get("SKYDIVE_STT_LANG", "en")
INITIAL_PROMPT = os.environ.get(
    "SKYDIVE_STT_PROMPT",
    "Skydive, Freefall, Open Chrome, Open Notepad, Open Calculator, Open Settings, Open YouTube, Type, Search, Click, Scroll, Pause, Stop, Queue, Extra task.",
)

_model_lock = threading.RLock()
_model: WhisperModel | None = None
_device = "cpu"


def _load_whisper(device: str, compute_type: str) -> WhisperModel:
    try:
        return WhisperModel(DEFAULT_MODEL, device=device, compute_type=compute_type, local_files_only=True)
    except Exception:
        return WhisperModel(DEFAULT_MODEL, device=device, compute_type=compute_type)


def get_model() -> WhisperModel:
    """Load and cache faster-whisper (GPU CUDA when available, automatic CPU fallback)."""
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


def decode_audio_16k(data: bytes) -> np.ndarray | None:
    """Decode WAV/FLAC/OGG bytes in memory to mono 16kHz float32 ndarray for faster-whisper."""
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


@asynccontextmanager
async def lifespan(_app: FastAPI):
    get_model()
    yield


app = FastAPI(title="Skydive Local Whisper STT", version="1.0.0", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": DEFAULT_MODEL, "device": _device}


@app.get("/v1/models")
def list_models() -> dict[str, object]:
    return {
        "object": "list",
        "data": [{"id": "whisper-1", "object": "model", "owned_by": "local"}],
    }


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
        if audio is None:
            suffix = Path(file.filename or "audio.wav").suffix or ".wav"
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(data)
                tmp_path = tmp.name
            target: np.ndarray | str = tmp_path
        else:
            target = audio

        stt_model = get_model()

        def _run_stt():
            global _model, _device
            with _model_lock:
                try:
                    segments, info = stt_model.transcribe(
                        target,
                        language=lang,
                        initial_prompt=prompt or INITIAL_PROMPT,
                        vad_filter=True,
                        beam_size=1,
                    )
                    txt = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
                    return txt, getattr(info, "language", lang or "")
                except Exception:
                    if _device != "cpu":
                        _model = _load_whisper("cpu", "int8")
                        _device = "cpu"
                        segments, info = _model.transcribe(
                            target,
                            language=lang,
                            initial_prompt=prompt or INITIAL_PROMPT,
                            vad_filter=True,
                            beam_size=1,
                        )
                        txt = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
                        return txt, getattr(info, "language", lang or "")
                    raise

        text, detected_lang = await asyncio.to_thread(_run_stt)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "text": text,
            "model": model,
            "language": detected_lang,
            "elapsed_ms": elapsed_ms,
        }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Local loopback Whisper server for Freefall/Skydive")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8178)
    args = parser.parse_args()
    get_model()
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning", log_config=None)


if __name__ == "__main__":
    main()
