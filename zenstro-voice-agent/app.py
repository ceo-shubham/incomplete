import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import soxr
import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from faster_whisper import WhisperModel
from fastrtc import (
    AlgoOptions,
    KokoroTTSOptions,
    ReplyOnPause,
    Stream,
    get_current_context,
    get_tts_model,
)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"
REPLIES_FILE = DATA_DIR / "replies.jsonl"

DATA_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR.mkdir(parents=True, exist_ok=True)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base.en")
TTS_VOICE = os.getenv("TTS_VOICE", "af_heart")
TTS_SPEED = float(os.getenv("TTS_SPEED", "1.05"))
REPLY_WEBHOOK_URL = os.getenv("REPLY_WEBHOOK_URL", "").strip()

OPENING_PITCH = (
    "Hi there! I'm calling from Zenstro, at zenstro dot in. "
    "We help startups and businesses ship production websites, custom software, "
    "and AI automation in rapid seven-day sprints without agency bloat. "
    "Do you have any upcoming web, software, or AI projects, or any quick question for us? "
    "Please share your reply now, and once your reply is done, you can end the call—"
    "your reply will be automatically saved and sent."
)

SYSTEM_PROMPT = """You are a friendly, confident, conversational voice representative calling on behalf of Zenstro (zenstro.in), a builder-led digital engineering studio founded by Shubham Pathak.

About Zenstro:
- Services: Web apps & websites (Zenstro Web), custom SaaS/ERP/CRM software (Zenstro Software), AI agents & workflow automation (Zenstro AI), Cloud & DevOps (Zenstro Cloud), Security, and IT Consulting.
- Edge: Direct builder-led execution without agency bloat or junior handoffs, rapid MVP sprints (as fast as 7 days on eligible projects), and milestone-protected delivery.

Voice rules:
- Keep every response crisp, warm, and natural for spoken audio: 1 to 2 short sentences maximum.
- No markdown, bullet points, asterisks, emojis, or URLs with slashes—say "zenstro dot in" if needed.
- Acknowledge the caller's short reply or answer their question clearly, confirm their reply has been noted for the team, and remind them they can end the call anytime once they are done."""

_lock = threading.Lock()
_sessions: dict[str, dict[str, Any]] = {}

print(f"[Zenstro] Loading Whisper STT ({WHISPER_MODEL}) on CPU int8...")
stt_model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
print(f"[Zenstro] Loading Kokoro TTS (voice={TTS_VOICE})...")
tts_model = get_tts_model("kokoro")
tts_options = KokoroTTSOptions(voice=TTS_VOICE, speed=TTS_SPEED, lang="en-us")
print("[Zenstro] Local voice models ready.")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_or_create_session(session_id: str) -> dict[str, Any]:
    with _lock:
        if session_id not in _sessions:
            _sessions[session_id] = {
                "session_id": session_id,
                "started_at": _now_iso(),
                "ended_at": None,
                "status": "active",
                "messages": [],
                "user_replies": [],
                "combined_reply": "",
                "webhook_sent": False,
            }
        return _sessions[session_id]


def _persist_replies_snapshot() -> None:
    """Rewrite replies.jsonl from saved/completed or non-empty sessions."""
    with _lock:
        records = [
            {
                "session_id": s["session_id"],
                "started_at": s["started_at"],
                "ended_at": s["ended_at"],
                "status": s["status"],
                "user_replies": s["user_replies"],
                "combined_reply": s["combined_reply"],
                "messages": s["messages"],
            }
            for s in _sessions.values()
            if s["user_replies"] or s["ended_at"] is not None
        ]
    records.sort(key=lambda r: r["started_at"], reverse=True)
    with REPLIES_FILE.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _load_persisted_replies() -> None:
    if not REPLIES_FILE.exists():
        return
    with REPLIES_FILE.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                sid = rec["session_id"]
                _sessions[sid] = {
                    "session_id": sid,
                    "started_at": rec.get("started_at", _now_iso()),
                    "ended_at": rec.get("ended_at"),
                    "status": rec.get("status", "ended"),
                    "messages": rec.get("messages", []),
                    "user_replies": rec.get("user_replies", []),
                    "combined_reply": rec.get("combined_reply", ""),
                    "webhook_sent": False,
                }
            except Exception:
                continue


def _forward_webhook(payload: dict[str, Any]) -> None:
    if not REPLY_WEBHOOK_URL:
        return
    try:
        httpx.post(REPLY_WEBHOOK_URL, json=payload, timeout=8.0)
    except Exception as exc:
        print(f"[Zenstro] Webhook delivery failed: {exc}")


def _transcribe_audio(audio: tuple[int, np.ndarray]) -> str:
    sample_rate, data = audio
    arr = np.squeeze(data).astype(np.float32)
    if arr.size == 0:
        return ""
    if np.max(np.abs(arr)) > 1.5:
        arr = arr / 32768.0
    # Skip tiny/silent bursts
    if arr.size < int(sample_rate * 0.25):
        return ""
    rms = float(np.sqrt(np.mean(np.square(arr))))
    if rms < 0.0025:
        return ""
    if sample_rate != 16000:
        arr = soxr.resample(arr, sample_rate, 16000).astype(np.float32)

    segments, _ = stt_model.transcribe(
        arr,
        beam_size=1,
        vad_filter=True,
        language="en",
    )
    text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
    return text


def _generate_llm_reply(session_id: str, user_text: str) -> str:
    session = _get_or_create_session(session_id)
    with _lock:
        history = [
            {"role": m["role"], "content": m["content"]}
            for m in session["messages"][-10:]
        ]

    payload = {
        "model": OLLAMA_MODEL,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *history],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.4, "num_predict": 120},
    }
    try:
        resp = httpx.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=30.0)
        resp.raise_for_status()
        reply = resp.json().get("message", {}).get("content", "").strip()
        if reply:
            return reply
    except Exception as exc:
        print(f"[Zenstro] Ollama fallback triggered ({exc})")

    return (
        "Thanks for sharing that! I've recorded your reply for the Zenstro team, "
        "and you can end the call anytime whenever you're ready."
    )


def _speak(text: str):
    for audio_chunk in tts_model.stream_tts_sync(text, options=tts_options):
        yield audio_chunk


def _current_session_id() -> str:
    try:
        ctx = get_current_context()
        return ctx.webrtc_id if ctx else "default"
    except RuntimeError:
        return "default"


def startup_pitch():
    session_id = _current_session_id()
    session = _get_or_create_session(session_id)
    with _lock:
        if not session["messages"]:
            session["messages"].append(
                {"role": "assistant", "content": OPENING_PITCH, "ts": _now_iso()}
            )
    yield from _speak(OPENING_PITCH)


def handle_user_speech(audio: tuple[int, np.ndarray]):
    session_id = _current_session_id()
    session = _get_or_create_session(session_id)

    t0 = time.perf_counter()
    user_text = _transcribe_audio(audio)
    if not user_text:
        return

    with _lock:
        session["messages"].append(
            {"role": "user", "content": user_text, "ts": _now_iso()}
        )
        session["user_replies"].append(user_text)
        session["combined_reply"] = " ".join(session["user_replies"])

    _persist_replies_snapshot()
    stt_ms = int((time.perf_counter() - t0) * 1000)

    t1 = time.perf_counter()
    reply_text = _generate_llm_reply(session_id, user_text)
    llm_ms = int((time.perf_counter() - t1) * 1000)

    with _lock:
        session["messages"].append(
            {"role": "assistant", "content": reply_text, "ts": _now_iso()}
        )
    _persist_replies_snapshot()
    print(f"[Zenstro][{session_id}] STT={stt_ms}ms LLM={llm_ms}ms | User: {user_text}")

    yield from _speak(reply_text)


_load_persisted_replies()

stream = Stream(
    handler=ReplyOnPause(
        handle_user_speech,
        startup_fn=startup_pitch,
        algo_options=AlgoOptions(
            audio_chunk_duration=0.6,
            started_talking_threshold=0.25,
            speech_threshold=0.12,
        ),
        can_interrupt=True,
    ),
    modality="audio",
    mode="send-receive",
    verbose=False,
)

app = FastAPI(title="Zenstro Local Voice Agent")
stream.mount(app)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health():
    ollama_ok = False
    models: list[str] = []
    try:
        r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=2.0)
        if r.status_code == 200:
            ollama_ok = True
            models = [m["name"] for m in r.json().get("models", [])]
    except Exception:
        pass
    return {
        "status": "ok",
        "ollama_connected": ollama_ok,
        "ollama_model": OLLAMA_MODEL,
        "available_models": models,
        "whisper_model": WHISPER_MODEL,
        "tts_voice": TTS_VOICE,
    }


@app.get("/api/session/{session_id}")
async def get_session(session_id: str):
    with _lock:
        session = _sessions.get(session_id)
        if not session:
            return {"session_id": session_id, "status": "waiting", "messages": [], "combined_reply": ""}
        return dict(session)


@app.post("/api/session/{session_id}/end")
async def end_session(session_id: str):
    session = _get_or_create_session(session_id)
    should_send_webhook = False
    with _lock:
        session["status"] = "ended"
        if session["ended_at"] is None:
            session["ended_at"] = _now_iso()
        session["combined_reply"] = " ".join(session["user_replies"])
        if session["user_replies"] and not session["webhook_sent"] and REPLY_WEBHOOK_URL:
            session["webhook_sent"] = True
            should_send_webhook = True
        payload = dict(session)

    _persist_replies_snapshot()
    if should_send_webhook:
        threading.Thread(target=_forward_webhook, args=(payload,), daemon=True).start()

    return JSONResponse(payload)


@app.get("/api/replies")
async def list_replies():
    with _lock:
        items = [
            {
                "session_id": s["session_id"],
                "started_at": s["started_at"],
                "ended_at": s["ended_at"],
                "status": s["status"],
                "user_replies": s["user_replies"],
                "combined_reply": s["combined_reply"],
                "messages": s["messages"],
            }
            for s in _sessions.values()
            if s["user_replies"] or s["ended_at"] is not None
        ]
    items.sort(key=lambda r: r["started_at"], reverse=True)
    return {"replies": items}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
