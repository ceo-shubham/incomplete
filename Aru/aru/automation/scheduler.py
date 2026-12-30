"""Background automation scheduler and recurring workflows for ARU & ZENSTRO."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

from aru.agents.orchestrator import AruOrchestrator
from aru.db import AruDatabase


def _parse_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


class AutomationScheduler:
    """Runs enabled ZENSTRO & Jarvis automations in a background thread."""

    def __init__(
        self,
        db: AruDatabase,
        orchestrator: AruOrchestrator,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.db = db
        self.orchestrator = orchestrator
        self.on_event = on_event
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def run_automation_now(self, name: str, *, use_llm: bool = True) -> dict[str, Any]:
        rows = [a for a in self.db.list_automations() if a["name"] == name]
        if not rows:
            return {"ok": False, "error": f"Automation {name!r} not found"}
        auto = rows[0]
        res = self.orchestrator.handle(
            auto["action_prompt"],
            preferred_agent=auto["agent_id"],
            use_llm=use_llm,
        )
        status = "ok" if res.ok else "error"
        self.db.record_automation_run(name, status, res.reply)
        event = {
            "type": "automation_run",
            "name": name,
            "agent_id": res.agent_id,
            "status": status,
            "reply": res.reply,
        }
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:
                pass
        return {"ok": res.ok, "name": name, "status": status, "output": res.reply}

    def tick_once(self, *, use_llm: bool = False) -> list[dict[str, Any]]:
        """Check all enabled automations and execute any that are due."""
        now = datetime.now(timezone.utc)
        results: list[dict[str, Any]] = []
        for auto in self.db.list_automations():
            if not auto["enabled"]:
                continue
            last_dt = _parse_iso(auto.get("last_run_at", ""))
            interval_sec = max(60, int(auto["interval_minutes"]) * 60)
            if last_dt is None or (now - last_dt).total_seconds() >= interval_sec:
                results.append(self.run_automation_now(auto["name"], use_llm=use_llm))
        return results

    def start(self, poll_seconds: float = 30.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.tick_once(use_llm=False)
                except Exception:
                    pass
                self._stop_event.wait(poll_seconds)

        self._thread = threading.Thread(target=_loop, name="aru-automation-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
