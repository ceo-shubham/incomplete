"""Local Ollama LLM bridge & Sellbird async transport (100% offline/local)."""
from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Any

import httpx

from aru.config import AruConfig


class OllamaBridge:
    """Manages local Ollama daemon at 127.0.0.1:11434 and routes models by task tier."""

    def __init__(self, config: AruConfig) -> None:
        self.config = config
        self.base_url = config.ollama_url.rstrip("/")

    def is_running(self, timeout: float = 1.5) -> bool:
        try:
            resp = httpx.get(f"{self.base_url}/api/tags", timeout=timeout)
            return resp.status_code == 200
        except Exception:
            return False

    def ensure_running(self, wait_seconds: float = 12.0) -> bool:
        if self.is_running():
            return True
        if not self.config.ollama_bin:
            return False
        env = os.environ.copy()
        env["OLLAMA_NO_CLOUD"] = "true"
        env["OLLAMA_HOST"] = self.base_url
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.Popen(
                [self.config.ollama_bin, "serve"],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError:
            return False
        deadline = time.monotonic() + wait_seconds
        while time.monotonic() < deadline:
            if self.is_running(timeout=1.0):
                return True
            time.sleep(0.5)
        return False

    def list_models(self) -> list[str]:
        try:
            resp = httpx.get(f"{self.base_url}/api/tags", timeout=3.0)
            resp.raise_for_status()
            data = resp.json()
            return [m["name"] for m in data.get("models", []) if "name" in m]
        except Exception:
            return []

    def pick_model(self, tier: str = "balanced") -> str:
        tier_map = {
            "fast": self.config.model_fast,
            "balanced": self.config.model_balanced,
            "coder": self.config.model_coder,
            "deep": self.config.model_deep,
        }
        preferred = tier_map.get(tier, self.config.model_balanced)
        available = self.list_models()
        if not available:
            return preferred
        if preferred in available:
            return preferred
        for fallback in (
            self.config.model_balanced,
            self.config.model_fast,
            self.config.model_coder,
            available[0],
        ):
            if fallback in available:
                return fallback
        return available[0]

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        tier: str = "balanced",
        model: str | None = None,
        expect_json: bool = False,
        temperature: float = 0.3,
        timeout: float = 120.0,
    ) -> dict[str, Any]:
        if not self.ensure_running():
            return {
                "ok": False,
                "model": model or self.pick_model(tier),
                "content": "",
                "error": "Local Ollama server is not running and could not be started.",
            }
        chosen_model = model or self.pick_model(tier)
        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature},
        }
        if expect_json:
            payload["format"] = "json"
        try:
            resp = httpx.post(f"{self.base_url}/api/chat", json=payload, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
            content = data.get("message", {}).get("content", "")
            return {"ok": True, "model": chosen_model, "content": content, "raw": data}
        except Exception as exc:
            return {"ok": False, "model": chosen_model, "content": "", "error": str(exc)}

    async def sellbird_transport(
        self,
        prompt: str,
        *,
        agent: str = "",
        task: str = "",
        timeout: int = 120,
        expect_json: bool = False,
    ) -> str:
        """Public Sellbird Brain transport seam routed 100% to local Ollama."""
        if not self.ensure_running():
            return ""
        chosen_model = self.pick_model("balanced")
        payload: dict[str, Any] = {
            "model": chosen_model,
            "messages": [
                {
                    "role": "system",
                    "content": f"You are Sellbird's {agent or 'outreach'} specialist operating locally for ZENSTRO. Task: {task}.",
                },
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "options": {"temperature": 0.3},
        }
        if expect_json:
            payload["format"] = "json"
        try:
            async with httpx.AsyncClient(timeout=float(timeout)) as client:
                resp = await client.post(f"{self.base_url}/api/chat", json=payload)
                resp.raise_for_status()
                return resp.json().get("message", {}).get("content", "")
        except Exception:
            return ""
