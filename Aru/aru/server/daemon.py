"""Local-only FastAPI IPC daemon for ARU background automation & CLI bridge.

Binds strictly to 127.0.0.1 (never exposed externally). Primary user interface
is the native PySide6 desktop app; this daemon supports background automation
triggers, VoiceStudio/Sellbird webhooks, and local CLI scripting.
"""
from __future__ import annotations

import threading
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel

from aru.runtime import AruRuntime


class ChatRequest(BaseModel):
    text: str
    agent_id: str | None = None
    use_llm: bool = True


class LeadRequest(BaseModel):
    company: str
    contact_name: str = ""
    email: str = ""
    website: str = ""


def create_app(runtime: AruRuntime) -> FastAPI:
    app = FastAPI(title="ARU • ZENSTRO Local IPC Daemon", version="1.0.0")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "assistant": runtime.config.assistant_name,
            "company": runtime.config.company_name,
            "owner": runtime.config.owner_name,
            "zero_cloud_api": runtime.config.zero_cloud_api,
            "ollama_running": runtime.ollama.is_running(timeout=0.5),
            "voicestudio_running": runtime.voice.is_running(),
        }

    @app.get("/dashboard")
    def dashboard() -> dict[str, Any]:
        return {
            "snapshot": runtime.db.dashboard_snapshot(),
            "telemetry": runtime.os_bridge.system_telemetry(),
            "sellbird": runtime.sellbird.status(),
            "agents": [a.describe() for a in runtime.agents.values()],
        }

    @app.post("/chat")
    def chat(req: ChatRequest) -> dict[str, Any]:
        res = runtime.orchestrator.handle(
            req.text, preferred_agent=req.agent_id, use_llm=req.use_llm
        )
        return {
            "ok": res.ok,
            "agent_id": res.agent_id,
            "agent_name": res.agent_name,
            "reply": res.reply,
            "model_used": res.model_used,
            "tools_used": res.tools_used,
            "duration_ms": res.duration_ms,
        }

    @app.post("/sellbird/leads")
    def add_lead(req: LeadRequest) -> dict[str, Any]:
        lead_id = runtime.db.add_lead(
            company=req.company,
            contact_name=req.contact_name,
            email=req.email,
            website=req.website,
            source="local_ipc",
        )
        return {"ok": True, "lead_id": lead_id}

    @app.post("/automations/{name}/run")
    def run_automation(name: str) -> dict[str, Any]:
        return runtime.scheduler.run_automation_now(name, use_llm=False)

    return app


def start_daemon_thread(runtime: AruRuntime) -> threading.Thread:
    import uvicorn

    app = create_app(runtime)
    config = uvicorn.Config(
        app,
        host=runtime.config.daemon_host,
        port=runtime.config.daemon_port,
        log_level="warning",
        log_config=None,
        use_colors=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="aru-ipc-daemon", daemon=True)
    thread.start()
    return thread
