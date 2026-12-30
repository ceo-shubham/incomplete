"""Human-in-the-loop safety confirmation helpers for side-effecting actions."""

from __future__ import annotations

from typing import Callable


ConfirmCallback = Callable[[str], bool]


def default_cli_confirm(action_summary: str) -> bool:
    """Prompt the user on stdin before executing a sensitive action."""
    try:
        answer = input(f"\n[ASONE CONFIRM] {action_summary}\nProceed? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


class SafetyGate:
    """Guards high-impact actions (sending email, UI clicks/typing, GitHub writes)."""

    def __init__(self, require_confirmation: bool = True, callback: ConfirmCallback | None = None) -> None:
        self.require_confirmation = require_confirmation
        self._callback = callback or default_cli_confirm

    def confirm(self, action_summary: str) -> bool:
        """Return True if confirmation passes or is disabled."""
        if not self.require_confirmation:
            return True
        return bool(self._callback(action_summary))
