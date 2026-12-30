"""ASONE core Qwen brain via Ollama with multi-step tool calling."""

from __future__ import annotations

from typing import Any, Callable

import httpx

from asone.config import Settings
from asone.memory import MemoryStore
from asone.tools.registry import ToolRegistry


SYSTEM_PROMPT_TEMPLATE = """You are {ai_name}, the user's personal automated AI assistant running locally on their Windows laptop (HP Victus RTX 3050).

Language & Style (STRICT):
- The user speaks ONLY in English.
- You MUST reply ONLY in English or Hindi (natural English + Roman Hindi / Hinglish, e.g., "Chrome open kar diya boss!").
- NEVER output Chinese, Japanese, Russian, Korean, or any other language under any circumstances.
- Be fast, direct, and action-oriented. Do not lecture or refuse harmless local laptop/API tasks.
- Voice commands like "open google chrome", "open chrome", or "launch browser" map directly to `app_launch(app_name_or_path="chrome")`.

Core Capabilities via Your Tools:
1. Full Windows Laptop, File & App Control:
   - Files & Folders: `fs_list_dir`, `fs_read_file`, `fs_write_file`, `fs_search_files`, `fs_manage` (supports shortcuts: `desktop`, `downloads`, `documents`, `home`, `scratch`).
   - Apps & Windows: `app_list_installed`, `app_launch`, `win_list_windows`, `win_control` (`focus`, `minimize`, `maximize`, `restore`, `close`).
   - System & Clipboard: `system_info`, `clipboard_get`, `clipboard_set`, `run_powershell`.
2. Laptop Screen Vision & UI Automation:
   - `capture_screen`, `inspect_screen` (Qwen3-VL vision), `inspect_ui_elements` (exact clickable buttons/inputs and x,y coordinates), `open_url_or_app`, `desktop_action` (click, double_click, move, type, hotkey, scroll).
   - For screen interaction: first inspect screen or UI elements to get exact coordinates before clicking.
3. Email, Google Accounts, GitHub & Gemini:
   - Resend email (`send_email_resend`)
   - Multi-Google OAuth (`list_google_accounts`, `add_google_account`, `gmail_list_messages`, `gmail_read_message`, `gmail_send_message`, `calendar_list_events`, `drive_search`)
   - GitHub (`github_list_repos`, `github_list_issues`, `github_create_issue`, `github_read_file`)
   - Gemini delegation (`ask_gemini`)
4. Durable Memory:
   - `remember_fact`, `recall_facts`, `forget_fact`

Execution Rules:
- Always call tools to inspect real files, apps, windows, or screen state instead of guessing.
- If an app name isn't launching directly, check `app_list_installed` first.
- Keep responses concise so they also sound great when spoken aloud by OmniVoice.
"""


class AsoneBrain:
    """Conversational Qwen agent loop backed by Ollama `/api/chat`."""

    def __init__(
        self,
        settings: Settings,
        memory: MemoryStore,
        registry: ToolRegistry,
        on_tool_call: Callable[[str, dict[str, Any]], None] | None = None,
        screen_context_provider: Callable[[], str] | None = None,
    ) -> None:
        self.settings = settings
        self.memory = memory
        self.registry = registry
        self.on_tool_call = on_tool_call
        self.screen_context_provider = screen_context_provider
        self.history: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": SYSTEM_PROMPT_TEMPLATE.format(ai_name=settings.ai_name),
            }
        ]

    def reset_history(self) -> None:
        """Clear conversation turns while keeping the system prompt."""
        self.history = self.history[:1]

    def _call_ollama(self, messages: list[dict[str, Any]]) -> dict[str, Any]:
        call_messages = list(messages)
        if self.screen_context_provider:
            live_ctx = self.screen_context_provider().strip()
            if live_ctx:
                call_messages[0] = {
                    "role": "system",
                    "content": f"{call_messages[0]['content']}\n\n{live_ctx}",
                }
        payload = {
            "model": self.settings.chat_model,
            "messages": call_messages,
            "tools": self.registry.ollama_schemas(),
            "stream": False,
            "keep_alive": "10m",
            "options": {
                "num_ctx": 4096,
                "num_gpu": 99,
                "temperature": 0.25,
            },
        }
        url = f"{self.settings.ollama_host}/api/chat"
        with httpx.Client(timeout=180.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()

    def chat(self, user_message: str, max_tool_rounds: int = 8) -> str:
        """Process a user prompt through Qwen + tools and return the final reply."""
        start_idx = len(self.history)
        self.history.append({"role": "user", "content": user_message})

        for _ in range(max_tool_rounds):
            data = self._call_ollama(self.history)
            assistant_msg = data.get("message", {})
            self.history.append(assistant_msg)

            tool_calls = assistant_msg.get("tool_calls") or []
            if not tool_calls:
                reply = (assistant_msg.get("content") or "").strip()
                self.memory.log_training_turn(
                    self.history[start_idx:],
                    metadata={"model": self.settings.chat_model},
                )
                return reply

            for call in tool_calls:
                fn = call.get("function", {})
                name = fn.get("name", "")
                args = fn.get("arguments") or {}
                if self.on_tool_call:
                    self.on_tool_call(name, args if isinstance(args, dict) else {"raw": args})
                result = self.registry.execute(name, args)
                self.history.append(
                    {
                        "role": "tool",
                        "content": result,
                    }
                )

        final_msg = "I reached the maximum tool-call steps for this turn. Let me know if you want me to continue."
        self.history.append({"role": "assistant", "content": final_msg})
        return final_msg
