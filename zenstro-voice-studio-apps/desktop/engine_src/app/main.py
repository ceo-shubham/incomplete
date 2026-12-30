"""FastAPI application for ZENSTRO Voice Studio (OmniVoice GPU TTS)."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Optional

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.text_parser import parse_uploaded_document, segment_text_into_lines
from app.tts_engine import OmniVoiceService, SynthesisParams, VOICE_DESIGN_OPTIONS

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(
    os.getenv("ZENSTRO_DATA_DIR")
    or (Path(os.getenv("LOCALAPPDATA", str(BASE_DIR))) / "ZenstroVoiceStudio" / "data")
)


class SegmentRequest(BaseModel):
    text: str
    split_sentences: bool = False


class VoiceConfigPayload(BaseModel):
    mode: str = "design"
    language: str = "Auto"
    gender: str = "Auto"
    age: str = "Auto"
    pitch: str = "Auto"
    style: str = "Default"
    accent: str = "Auto"
    voice_id: Optional[str] = None
    ref_text: Optional[str] = None
    speed: float = Field(default=0.85, ge=0.5, le=1.8)
    num_step: int = Field(default=16, ge=4, le=64)
    guidance_scale: float = Field(default=2.0, ge=0.0, le=5.0)
    denoise: bool = True
    normalize_text: bool = False

    def to_params(self) -> SynthesisParams:
        return SynthesisParams(
            mode=self.mode,
            language=self.language,
            gender=self.gender,
            age=self.age,
            pitch=self.pitch,
            style=self.style,
            accent=self.accent,
            voice_id=self.voice_id,
            ref_text=self.ref_text,
            speed=self.speed,
            num_step=self.num_step,
            guidance_scale=self.guidance_scale,
            denoise=self.denoise,
            normalize_text=self.normalize_text,
        )


class SynthesizeLineRequest(VoiceConfigPayload):
    text: str = Field(..., min_length=1)


class FullExportRequest(VoiceConfigPayload):
    lines: list[str] = Field(..., min_length=1)
    gap_ms: int = Field(default=350, ge=0, le=2000)
    export_format: str = "wav"
    title: str = "Zenstro Voice Export"


def create_app(tts_service: Optional[OmniVoiceService] = None) -> FastAPI:
    """Create and configure the FastAPI instance."""
    app = FastAPI(title="ZENSTRO Voice Studio — OmniVoice GPU")
    app.state.tts = tts_service or OmniVoiceService(data_dir=DATA_DIR, auto_load=True)

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/health")
    def health(request: Request) -> dict[str, Any]:
        return request.app.state.tts.get_health()

    @app.get("/api/meta")
    def meta(request: Request) -> dict[str, Any]:
        svc: OmniVoiceService = request.app.state.tts
        return {
            "languages": svc.get_languages(),
            "voice_design_options": VOICE_DESIGN_OPTIONS,
            "voices": svc.list_voices(),
            "exports": svc.list_exports(),
        }

    @app.post("/api/parse-file")
    async def parse_file(
        file: UploadFile = File(...),
        split_sentences: bool = Form(False),
    ) -> dict[str, Any]:
        raw = await file.read()
        if len(raw) > 10 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="File exceeds 10 MB limit.")
        try:
            text = parse_uploaded_document(file.filename or "upload.txt", raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        lines = segment_text_into_lines(text, split_sentences=split_sentences)
        return {
            "filename": file.filename or "upload.txt",
            "text": text,
            "lines": lines,
            "char_count": len(text),
        }

    @app.post("/api/segment")
    def segment_text(payload: SegmentRequest) -> dict[str, Any]:
        lines = segment_text_into_lines(
            payload.text, split_sentences=payload.split_sentences
        )
        return {"lines": lines, "count": len(lines)}

    @app.post("/api/voices/clone")
    async def upload_clone_voice(
        request: Request,
        audio: UploadFile = File(...),
        name: str = Form(""),
        ref_text: str = Form(""),
        auto_transcribe: bool = Form(True),
    ) -> dict[str, Any]:
        svc: OmniVoiceService = request.app.state.tts
        raw = await audio.read()
        if len(raw) > 25 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Audio exceeds 25 MB limit.")
        try:
            record = svc.save_voice_profile(
                name=name,
                audio_bytes=raw,
                original_filename=audio.filename or "reference.wav",
                ref_text=ref_text,
                auto_transcribe=auto_transcribe,
            )
            return {"voice": record}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.delete("/api/voices/{voice_id}")
    def delete_voice(voice_id: str, request: Request) -> dict[str, Any]:
        request.app.state.tts.delete_voice_profile(voice_id)
        return {"deleted": voice_id}

    @app.post("/api/stt/transcribe")
    async def transcribe_speech(
        request: Request,
        audio: UploadFile = File(...),
        language: str = Form("Auto"),
    ) -> dict[str, Any]:
        svc: OmniVoiceService = request.app.state.tts
        raw = await audio.read()
        if len(raw) > 25 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="Audio exceeds 25 MB limit.")
        try:
            return svc.transcribe_audio(
                audio_bytes=raw,
                filename=audio.filename or "mic.wav",
                language=language,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/synthesize/line")
    def synthesize_line(payload: SynthesizeLineRequest, request: Request) -> Response:
        svc: OmniVoiceService = request.app.state.tts
        try:
            result = svc.synthesize_line(payload.text, payload.to_params())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

        headers = {
            "X-Synth-Duration": f"{result.duration_s:.3f}",
            "X-Synth-Latency": f"{result.latency_s:.3f}",
            "X-Synth-RTF": f"{result.rtf:.3f}",
            "X-Cache-Hit": "true" if result.cache_hit else "false",
            "X-Device": result.device,
            "Cache-Control": "no-store",
        }
        return Response(content=result.wav_bytes, media_type="audio/wav", headers=headers)

    @app.post("/api/jobs/full")
    def start_full_job(payload: FullExportRequest, request: Request) -> dict[str, Any]:
        svc: OmniVoiceService = request.app.state.tts
        try:
            job = svc.start_full_export_job(
                lines=payload.lines,
                params=payload.to_params(),
                gap_ms=payload.gap_ms,
                export_format=payload.export_format,
                title=payload.title,
            )
            return job.to_dict()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str, request: Request) -> dict[str, Any]:
        job = request.app.state.tts.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found.")
        return job.to_dict()

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
        ok = request.app.state.tts.cancel_job(job_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Job not found.")
        return {"cancelled": True, "job_id": job_id}

    @app.get("/api/exports")
    def list_exports(request: Request) -> dict[str, Any]:
        return {"exports": request.app.state.tts.list_exports()}

    @app.get("/api/exports/{export_id}")
    def download_export(export_id: str, request: Request) -> FileResponse:
        svc: OmniVoiceService = request.app.state.tts
        try:
            path, fmt = svc.resolve_export_path(export_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        media_type = "audio/mpeg" if fmt == "mp3" else "audio/wav"
        return FileResponse(path=path, media_type=media_type, filename=path.name)

    @app.delete("/api/exports/{export_id}")
    def delete_export(export_id: str, request: Request) -> dict[str, Any]:
        request.app.state.tts.delete_export(export_id)
        return {"deleted": export_id}

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    return app


def main() -> None:
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8010"))
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
