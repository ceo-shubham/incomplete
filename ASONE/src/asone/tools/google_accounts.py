"""Multi-account Google OAuth (Gmail, Calendar, Drive) tools for ASONE."""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from asone.config import Settings
from asone.safety import SafetyGate
from asone.tools.registry import ToolRegistry


GOOGLE_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive.readonly",
]


def _sanitize_label(label: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", label.strip().lower()).strip("_")
    if not cleaned:
        raise ValueError("Account label must contain letters or digits (e.g. 'personal', 'work').")
    return cleaned


class GoogleAccountManager:
    """Manages OAuth credentials for multiple labeled Google accounts."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _client_config(self) -> dict[str, Any]:
        if not (self.settings.google_client_id and self.settings.google_client_secret):
            raise RuntimeError("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set in .env.")
        redirect_uri = self.settings.google_redirect_uri or "http://localhost:8085/"
        return {
            "installed": {
                "client_id": self.settings.google_client_id,
                "client_secret": self.settings.google_client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri, "http://localhost"],
            }
        }

    def _token_path(self, label: str) -> Path:
        return self.settings.google_tokens_dir / f"{_sanitize_label(label)}.json"

    def list_accounts(self) -> list[dict[str, str]]:
        """List saved Google account labels and their associated email addresses."""
        accounts: list[dict[str, str]] = []
        for token_file in sorted(self.settings.google_tokens_dir.glob("*.json")):
            label = token_file.stem
            email = ""
            try:
                data = json.loads(token_file.read_text(encoding="utf-8"))
                email = data.get("account_email", "")
            except Exception:
                pass
            accounts.append({"label": label, "email": email})
        return accounts

    def add_account(self, label: str) -> dict[str, Any]:
        """Run interactive browser OAuth flow on a fixed redirect URI and persist credentials."""
        clean = _sanitize_label(label)
        redirect_uri = self.settings.google_redirect_uri or "http://localhost:8085/"
        parsed = urlparse(redirect_uri)
        host = parsed.hostname or "localhost"
        port = parsed.port or 8085

        flow = InstalledAppFlow.from_client_config(self._client_config(), GOOGLE_SCOPES)
        creds = flow.run_local_server(
            host=host,
            port=port,
            open_browser=True,
            prompt="consent",
            access_type="offline",
            success_message="ASONE connected this Google account! You can close this browser tab.",
        )

        oauth2 = build("oauth2", "v2", credentials=creds, cache_discovery=False)
        user_info = oauth2.userinfo().get().execute()
        email = user_info.get("email", "")

        payload = json.loads(creds.to_json())
        payload["account_email"] = email
        token_path = self._token_path(clean)
        token_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return {"ok": True, "label": clean, "email": email}

    def get_credentials(self, label: str) -> Credentials:
        """Load and refresh credentials for `label`."""
        clean = _sanitize_label(label)
        token_path = self._token_path(clean)
        if not token_path.exists():
            raise FileNotFoundError(
                f"Google account '{clean}' is not connected yet. Call add_google_account(label='{clean}') first."
            )
        info = json.loads(token_path.read_text(encoding="utf-8"))
        creds = Credentials.from_authorized_user_info(info, GOOGLE_SCOPES)
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            refreshed = json.loads(creds.to_json())
            if "account_email" in info:
                refreshed["account_email"] = info["account_email"]
            token_path.write_text(json.dumps(refreshed, indent=2), encoding="utf-8")
        return creds


def register_google_tools(registry: ToolRegistry, settings: Settings, safety: SafetyGate) -> None:
    """Register multi-account Google OAuth, Gmail, Calendar, and Drive tools."""
    manager = GoogleAccountManager(settings)

    def list_google_accounts() -> dict[str, Any]:
        return {"ok": True, "accounts": manager.list_accounts()}

    def add_google_account(label: str) -> dict[str, Any]:
        if not safety.confirm(f"Open browser to connect Google account under label '{label}'"):
            return {"ok": False, "cancelled": True}
        return manager.add_account(label)

    def gmail_list_messages(account: str, query: str = "", max_results: int = 10) -> dict[str, Any]:
        creds = manager.get_credentials(account)
        gmail = build("gmail", "v1", credentials=creds, cache_discovery=False)
        res = gmail.users().messages().list(userId="me", q=query, maxResults=min(max_results, 25)).execute()
        items = []
        for msg in res.get("messages", []):
            meta = (
                gmail.users()
                .messages()
                .get(userId="me", id=msg["id"], format="metadata", metadataHeaders=["From", "Subject", "Date"])
                .execute()
            )
            headers = {h["name"]: h["value"] for h in meta.get("payload", {}).get("headers", [])}
            items.append(
                {
                    "id": msg["id"],
                    "from": headers.get("From", ""),
                    "subject": headers.get("Subject", ""),
                    "date": headers.get("Date", ""),
                    "snippet": meta.get("snippet", ""),
                }
            )
        return {"ok": True, "account": account, "messages": items}

    def gmail_read_message(account: str, message_id: str) -> dict[str, Any]:
        creds = manager.get_credentials(account)
        gmail = build("gmail", "v1", credentials=creds, cache_discovery=False)
        msg = gmail.users().messages().get(userId="me", id=message_id, format="full").execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        body = _extract_gmail_text(msg.get("payload", {}))
        return {
            "ok": True,
            "id": message_id,
            "from": headers.get("From", ""),
            "to": headers.get("To", ""),
            "subject": headers.get("Subject", ""),
            "date": headers.get("Date", ""),
            "body": body[:10000],
        }

    def gmail_send_message(account: str, to: str, subject: str, body: str) -> dict[str, Any]:
        if not safety.confirm(f"Send Gmail from account '{account}' to '{to}' | Subject: '{subject}'"):
            return {"ok": False, "cancelled": True}
        creds = manager.get_credentials(account)
        gmail = build("gmail", "v1", credentials=creds, cache_discovery=False)
        email_msg = EmailMessage()
        email_msg["To"] = to
        email_msg["Subject"] = subject
        email_msg.set_content(body)
        encoded = base64.urlsafe_b64encode(email_msg.as_bytes()).decode("ascii")
        sent = gmail.users().messages().send(userId="me", body={"raw": encoded}).execute()
        return {"ok": True, "id": sent.get("id")}

    def calendar_list_events(account: str, days: int = 7, max_results: int = 15) -> dict[str, Any]:
        creds = manager.get_credentials(account)
        cal = build("calendar", "v3", credentials=creds, cache_discovery=False)
        now = datetime.now(timezone.utc)
        time_min = now.isoformat()
        time_max = (now + timedelta(days=max(days, 1))).isoformat()
        events_res = (
            cal.events()
            .list(
                calendarId="primary",
                timeMin=time_min,
                timeMax=time_max,
                maxResults=min(max_results, 50),
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        events = [
            {
                "id": ev.get("id"),
                "summary": ev.get("summary", "(No title)"),
                "start": ev.get("start", {}).get("dateTime") or ev.get("start", {}).get("date"),
                "end": ev.get("end", {}).get("dateTime") or ev.get("end", {}).get("date"),
            }
            for ev in events_res.get("items", [])
        ]
        return {"ok": True, "account": account, "events": events}

    def drive_search(account: str, query: str, max_results: int = 10) -> dict[str, Any]:
        creds = manager.get_credentials(account)
        drive = build("drive", "v3", credentials=creds, cache_discovery=False)
        safe_q = query.replace("'", "\\'")
        res = (
            drive.files()
            .list(
                q=f"name contains '{safe_q}' and trashed = false",
                pageSize=min(max_results, 25),
                fields="files(id, name, mimeType, modifiedTime, webViewLink)",
            )
            .execute()
        )
        return {"ok": True, "account": account, "files": res.get("files", [])}

    registry.register(
        name="list_google_accounts",
        description="List all connected Google account labels and email addresses.",
        parameters={"type": "object", "properties": {}},
        handler=list_google_accounts,
    )
    registry.register(
        name="add_google_account",
        description="Connect another Google account via browser OAuth under a custom label (e.g. 'personal', 'work').",
        parameters={
            "type": "object",
            "properties": {"label": {"type": "string", "description": "Short label for this Google account."}},
            "required": ["label"],
        },
        handler=add_google_account,
    )
    registry.register(
        name="gmail_list_messages",
        description="List/search recent Gmail messages for a connected Google account label.",
        parameters={
            "type": "object",
            "properties": {
                "account": {"type": "string", "description": "Connected Google account label."},
                "query": {"type": "string", "description": "Gmail search query, e.g. 'is:unread'."},
                "max_results": {"type": "integer"},
            },
            "required": ["account"],
        },
        handler=gmail_list_messages,
    )
    registry.register(
        name="gmail_read_message",
        description="Read full contents of a Gmail message by ID.",
        parameters={
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "message_id": {"type": "string"},
            },
            "required": ["account", "message_id"],
        },
        handler=gmail_read_message,
    )
    registry.register(
        name="gmail_send_message",
        description="Send an email directly from a connected Google account (requires confirmation).",
        parameters={
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["account", "to", "subject", "body"],
        },
        handler=gmail_send_message,
    )
    registry.register(
        name="calendar_list_events",
        description="List upcoming Google Calendar events for a connected Google account.",
        parameters={
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "days": {"type": "integer"},
                "max_results": {"type": "integer"},
            },
            "required": ["account"],
        },
        handler=calendar_list_events,
    )
    registry.register(
        name="drive_search",
        description="Search files in Google Drive by filename for a connected Google account.",
        parameters={
            "type": "object",
            "properties": {
                "account": {"type": "string"},
                "query": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": ["account", "query"],
        },
        handler=drive_search,
    )


def _extract_gmail_text(payload: dict[str, Any]) -> str:
    """Recursively extract plain-text body from a Gmail message payload."""
    mime = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data")
    if mime == "text/plain" and body_data:
        return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
    for part in payload.get("parts", []) or []:
        text = _extract_gmail_text(part)
        if text:
            return text
    if body_data:
        return base64.urlsafe_b64decode(body_data).decode("utf-8", errors="replace")
    return ""
