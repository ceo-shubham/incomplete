import os
import subprocess
from fastapi import FastAPI, BackgroundTasks, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session
from database import get_db, CallRecord, CallReply, Client
from calling_service import execute_call_campaign, phone_ctl
from audio_bridge import AudioBridge
from config import OLLAMA_URL, OLLAMA_MODEL

app = FastAPI(title="Zenstro Local SIM Voice Engine API")

class CallRequest(BaseModel):
    phone: str
    name: str = "Prospect"
    client_type: str = "new"  # "new" or "existing"

@app.get("/api/status")
def get_system_status():
    import httpx
    dev_info = phone_ctl.get_device_info()
    ollama_ok = False
    try:
        r = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=2.0)
        ollama_ok = (r.status_code == 200)
    except Exception:
        pass

    return {
        "status": "online",
        "phone": dev_info,
        "ollama": {
            "online": ollama_ok,
            "model": OLLAMA_MODEL
        },
        "audio_devices_count": len(AudioBridge.list_devices())
    }

@app.post("/api/call")
def dispatch_call(req: CallRequest, background_tasks: BackgroundTasks):
    # Run in background to not block HTTP response
    background_tasks.add_task(execute_call_campaign, req.phone, req.name, req.client_type)
    return {
        "status": "queued",
        "phone": req.phone,
        "name": req.name,
        "client_type": req.client_type,
        "message": f"Calling process queued for {req.phone} using local SIM."
    }

@app.get("/api/calls")
def list_calls(limit: int = 50, db: Session = Depends(get_db)):
    records = db.query(CallRecord).order_by(CallRecord.started_at.desc()).limit(limit).all()
    return [{
        "id": c.id,
        "phone": c.phone,
        "attempt_number": c.attempt_number,
        "status": c.status,
        "duration_seconds": c.duration_seconds,
        "started_at": c.started_at.isoformat() if c.started_at else None,
        "ended_at": c.ended_at.isoformat() if c.ended_at else None
    } for c in records]

@app.get("/api/replies")
def list_replies(limit: int = 50, db: Session = Depends(get_db)):
    records = db.query(CallReply).order_by(CallReply.created_at.desc()).limit(limit).all()
    return [{
        "id": r.id,
        "call_id": r.call_id,
        "phone": r.phone,
        "raw_text": r.raw_text,
        "summary": r.summary,
        "interest_level": r.interest_level,
        "created_at": r.created_at.isoformat() if r.created_at else None
    } for r in records]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api_server:app", host="127.0.0.1", port=8000, reload=False)
