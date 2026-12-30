"""Resend email sending tool for ASONE."""

from __future__ import annotations

from typing import Any

import httpx

from asone.config import Settings
from asone.safety import SafetyGate
from asone.tools.registry import ToolRegistry


RESEND_API_URL = "https://api.resend.com/emails"


def register_resend_tools(registry: ToolRegistry, settings: Settings, safety: SafetyGate) -> None:
    """Register Resend email tools."""

    def send_email_resend(
        to: list[str] | str,
        subject: str,
        text: str,
        html: str | None = None,
        from_email: str | None = None,
    ) -> dict[str, Any]:
        if not settings.resend_api_key:
            return {"ok": False, "error": "RESEND_API_KEY is not configured in .env."}

        recipients = [to] if isinstance(to, str) else list(to)
        sender = (from_email or settings.resend_from_email).strip()
        summary = f"Send email via Resend from '{sender}' to {recipients} | Subject: '{subject}'"
        if not safety.confirm(summary):
            return {"ok": False, "cancelled": True, "message": "User declined email send."}

        payload: dict[str, Any] = {
            "from": sender,
            "to": recipients,
            "subject": subject,
            "text": text,
        }
        if html:
            payload["html"] = html

        headers = {
            "Authorization": f"Bearer {settings.resend_api_key}",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(RESEND_API_URL, json=payload, headers=headers)
            if resp.status_code >= 400:
                return {"ok": False, "status_code": resp.status_code, "error": resp.text}
            return {"ok": True, "result": resp.json()}

    registry.register(
        name="send_email_resend",
        description="Send an email using the Resend API. Requires user confirmation unless disabled.",
        parameters={
            "type": "object",
            "properties": {
                "to": {
                    "oneOf": [
                        {"type": "string"},
                        {"type": "array", "items": {"type": "string"}},
                    ],
                    "description": "Recipient email address or list of email addresses.",
                },
                "subject": {"type": "string", "description": "Email subject line."},
                "text": {"type": "string", "description": "Plain-text email body."},
                "html": {"type": "string", "description": "Optional HTML body."},
                "from_email": {"type": "string", "description": "Optional sender override."},
            },
            "required": ["to", "subject", "text"],
        },
        handler=send_email_resend,
    )
