"""GitHub API tools for ASONE."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from asone.config import Settings
from asone.safety import SafetyGate
from asone.tools.registry import ToolRegistry


GITHUB_API_BASE = "https://api.github.com"


def register_github_tools(registry: ToolRegistry, settings: Settings, safety: SafetyGate) -> None:
    """Register GitHub repository and issue tools."""

    def _headers() -> dict[str, str]:
        return {
            "Authorization": f"Bearer {settings.github_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _require_token() -> dict[str, Any] | None:
        if not settings.github_token:
            return {"ok": False, "error": "GITHUB_TOKEN is not configured in .env."}
        return None

    def github_list_repos(limit: int = 15) -> dict[str, Any]:
        if err := _require_token():
            return err
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(
                f"{GITHUB_API_BASE}/user/repos",
                params={"sort": "updated", "per_page": min(max(limit, 1), 100)},
                headers=_headers(),
            )
            if resp.status_code >= 400:
                return {"ok": False, "status_code": resp.status_code, "error": resp.text}
            repos = [
                {
                    "full_name": r["full_name"],
                    "private": r["private"],
                    "default_branch": r.get("default_branch"),
                    "url": r["html_url"],
                }
                for r in resp.json()
            ]
            return {"ok": True, "repos": repos}

    def github_list_issues(repo: str, state: str = "open", limit: int = 15) -> dict[str, Any]:
        if err := _require_token():
            return err
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(
                f"{GITHUB_API_BASE}/repos/{repo}/issues",
                params={"state": state, "per_page": min(max(limit, 1), 50)},
                headers=_headers(),
            )
            if resp.status_code >= 400:
                return {"ok": False, "status_code": resp.status_code, "error": resp.text}
            issues = [
                {
                    "number": i["number"],
                    "title": i["title"],
                    "state": i["state"],
                    "url": i["html_url"],
                }
                for i in resp.json()
            ]
            return {"ok": True, "issues": issues}

    def github_create_issue(repo: str, title: str, body: str = "") -> dict[str, Any]:
        if err := _require_token():
            return err
        if not safety.confirm(f"Create GitHub issue in '{repo}': '{title}'"):
            return {"ok": False, "cancelled": True, "message": "User declined GitHub issue creation."}
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{GITHUB_API_BASE}/repos/{repo}/issues",
                json={"title": title, "body": body},
                headers=_headers(),
            )
            if resp.status_code >= 400:
                return {"ok": False, "status_code": resp.status_code, "error": resp.text}
            data = resp.json()
            return {"ok": True, "number": data["number"], "url": data["html_url"]}

    def github_read_file(repo: str, path: str, ref: str | None = None) -> dict[str, Any]:
        if err := _require_token():
            return err
        params = {"ref": ref} if ref else {}
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(
                f"{GITHUB_API_BASE}/repos/{repo}/contents/{path.lstrip('/')}",
                params=params,
                headers=_headers(),
            )
            if resp.status_code >= 400:
                return {"ok": False, "status_code": resp.status_code, "error": resp.text}
            data = resp.json()
            content = data.get("content", "")
            decoded = base64.b64decode(content).decode("utf-8", errors="replace") if content else ""
            return {"ok": True, "path": data.get("path"), "content": decoded[:12000]}

    registry.register(
        name="github_list_repos",
        description="List GitHub repositories accessible with the configured token.",
        parameters={
            "type": "object",
            "properties": {"limit": {"type": "integer", "description": "Max repos to return (1-100)."}},
        },
        handler=github_list_repos,
    )
    registry.register(
        name="github_list_issues",
        description="List issues in a GitHub repository (owner/repo).",
        parameters={
            "type": "object",
            "properties": {
                "repo": {"type": "string", "description": "Repository in 'owner/name' format."},
                "state": {"type": "string", "enum": ["open", "closed", "all"]},
                "limit": {"type": "integer"},
            },
            "required": ["repo"],
        },
        handler=github_list_issues,
    )
    registry.register(
        name="github_create_issue",
        description="Create a new GitHub issue in owner/repo (requires confirmation).",
        parameters={
            "type": "object",
            "properties": {
                "repo": {"type": "string"},
                "title": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["repo", "title"],
        },
        handler=github_create_issue,
    )
    registry.register(
        name="github_read_file",
        description="Read a file from a GitHub repository.",
        parameters={
            "type": "object",
            "properties": {
                "repo": {"type": "string"},
                "path": {"type": "string"},
                "ref": {"type": "string"},
            },
            "required": ["repo", "path"],
        },
        handler=github_read_file,
    )
