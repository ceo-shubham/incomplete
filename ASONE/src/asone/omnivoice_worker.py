"""Local GPU OmniVoice TTS worker (runs inside OmniVoice's CUDA .venv)."""

from __future__ import annotations

import argparse
import io
import os
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
import torch
from omnivoice import OmniVoice


def _wav_bytes(audio_arr: np.ndarray, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    sf.write(buf, audio_arr, sample_rate, format="WAV")
    return buf.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description="ASONE OmniVoice GPU TTS server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument("--ref-audio", type=str, default=os.getenv("OMNIVOICE_REF_AUDIO", ""))
    parser.add_argument("--ref-text", type=str, default=os.getenv("OMNIVOICE_REF_TEXT", ""))
    parser.add_argument("--instruct", type=str, default="male, young adult, moderate pitch, indian accent")
    args = parser.parse_args()

    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    dtype = torch.float16 if device.startswith("cuda") else torch.float32
    print(f"[OmniVoice] Loading k2-fsa/OmniVoice on {device} ({dtype})...", flush=True)
    model = OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map=device, dtype=dtype)

    clone_prompt = None
    ref_path = Path(args.ref_audio) if args.ref_audio else None
    if ref_path and ref_path.exists():
        print(f"[OmniVoice] Encoding reference voice: {ref_path.name}", flush=True)
        clone_prompt = model.create_voice_clone_prompt(
            ref_audio=str(ref_path),
            ref_text=args.ref_text or None,
        )

    infer_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                payload = f'{{"ok": true, "device": "{device}", "cloned": {str(clone_prompt is not None).lower()}}}'.encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/speak":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            import json

            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8")) if length > 0 else {}
            text = (body.get("text") or "").strip()
            if not text:
                self.send_error(HTTPStatus.BAD_REQUEST, "Missing text")
                return

            num_step = int(body.get("num_step", 16))
            speed = float(body.get("speed", 1.0))

            with infer_lock:
                if clone_prompt is not None:
                    audio = model.generate(
                        text=text,
                        voice_clone_prompt=clone_prompt,
                        num_step=num_step,
                        speed=speed,
                    )
                else:
                    audio = model.generate(
                        text=text,
                        instruct=args.instruct,
                        num_step=num_step,
                        speed=speed,
                    )
                wav = _wav_bytes(audio[0], 24000)
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(wav)))
            self.end_headers()
            self.wfile.write(wav)

    print(f"[OmniVoice] Ready at http://{args.host}:{args.port}", flush=True)
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
