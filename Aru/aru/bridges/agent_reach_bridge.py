"""Agent-Reach CLI bridge for internet, GitHub, YouTube, and social intelligence."""
from __future__ import annotations

import json
import subprocess
from typing import Any

import httpx
import trafilatura

from aru.config import AruConfig


class AgentReachBridge:
    """Wraps pre-installed agent-reach CLI (JSON mode) with trafilatura fallback."""

    def __init__(self, config: AruConfig) -> None:
        self.config = config
        self.bin_path = config.agent_reach_bin

    def doctor(self) -> dict[str, Any]:
        if not self.bin_path:
            return {"ok": False, "error": "agent-reach executable not found"}
        try:
            proc = subprocess.run(
                [self.bin_path, "doctor", "--text"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            return {"ok": proc.returncode == 0, "bin": self.bin_path, "report": proc.stdout.strip()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def run_action(self, args: list[str], timeout: int = 45) -> dict[str, Any]:
        if not self.bin_path:
            return {"ok": False, "error": {"code": "MISSING_BIN", "message": "agent-reach not found"}}
        try:
            proc = subprocess.run(
                [self.bin_path, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
            out = proc.stdout.strip()
            if out.startswith("{") or out.startswith("["):
                try:
                    return json.loads(out)
                except json.JSONDecodeError:
                    pass
            return {
                "ok": proc.returncode == 0,
                "raw_stdout": out,
                "raw_stderr": proc.stderr.strip(),
            }
        except Exception as exc:
            return {"ok": False, "error": {"code": "EXEC_ERROR", "message": str(exc)}}

    def read_url(self, url: str) -> dict[str, Any]:
        if self.bin_path:
            res = self.run_action(["read", url])
            if res.get("ok"):
                return res
        # Clean local fallback via httpx + trafilatura
        try:
            resp = httpx.get(url, follow_redirects=True, timeout=20.0, headers={"User-Agent": "ZENSTRO-ARU/1.0"})
            resp.raise_for_status()
            extracted = trafilatura.extract(resp.text) or ""
            return {
                "ok": True,
                "fallback": "trafilatura",
                "items": [{"title": url, "url": str(resp.url), "text": extracted[:6000]}],
            }
        except Exception as exc:
            return {"ok": False, "error": {"code": "FETCH_FAILED", "message": str(exc)}}

    def search(self, channel: str, query: str, action: str = "search") -> dict[str, Any]:
        return self.run_action([channel, action, query])

    def youtube_subtitle(self, video_url_or_id: str) -> dict[str, Any]:
        return self.run_action(["youtube", "subtitle", video_url_or_id])
