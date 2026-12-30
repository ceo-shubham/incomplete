"""Always-on background full-screen watcher tracking live window and visual changes."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import mss
import numpy as np
import pygetwindow as gw
from PIL import Image

from asone.tools.registry import ToolRegistry


@dataclass(frozen=True)
class ScreenEvent:
    """Represents a detected window switch or visual screen change."""

    timestamp: str
    active_window: str
    change_pct: float
    kind: str


class ScreenWatcher:
    """Continuously monitors the complete screen and logs visual/window changes until turned off."""

    def __init__(
        self,
        screenshots_dir: Path,
        interval_seconds: float = 2.0,
        diff_threshold_pct: float = 1.5,
        enabled: bool = True,
        on_change: Callable[[ScreenEvent], None] | None = None,
    ) -> None:
        self.screenshots_dir = screenshots_dir
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.interval_seconds = interval_seconds
        self.diff_threshold_pct = diff_threshold_pct
        self.on_change = on_change

        self._enabled = enabled
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._prev_thumb: np.ndarray | None = None
        self._prev_window: str = ""
        self._last_resolution: tuple[int, int] = (0, 0)
        self._events: deque[ScreenEvent] = deque(maxlen=20)

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, value: bool) -> None:
        """Enable or disable automatic continuous screen watching."""
        with self._lock:
            self._enabled = bool(value)

    def start(self) -> None:
        """Start the background screen-watching thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="asone-screen-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the background screen-watching thread."""
        self._stop_event.set()

    def recent_events(self, limit: int = 8) -> list[dict[str, Any]]:
        """Return recent screen change events."""
        with self._lock:
            items = list(self._events)[-limit:]
        return [
            {
                "timestamp": e.timestamp,
                "active_window": e.active_window,
                "change_pct": round(e.change_pct, 2),
                "kind": e.kind,
            }
            for e in items
        ]

    def live_context_summary(self) -> str:
        """Build a concise live screen-state snippet for ASONE's prompt."""
        with self._lock:
            if not self._enabled:
                return ""
            win = self._prev_window or "Unknown"
            w, h = self._last_resolution
            recent = list(self._events)[-5:]
        lines = [
            f"[LIVE SCREEN WATCHER: ON | Screen: {w}x{h} | Active Window: {win} | Latest PNG: {self.screenshots_dir / 'latest.png'}]"
        ]
        if recent:
            lines.append("Recent screen changes:")
            for ev in recent:
                lines.append(f"- {ev.timestamp} [{ev.kind} {ev.change_pct:.1f}%] {ev.active_window}")
        return "\n".join(lines)

    def _capture_once(self) -> None:
        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        thumb = np.asarray(img.convert("L").resize((160, 90)), dtype=np.float32)
        active = gw.getActiveWindow()
        win_title = (active.title or "").strip() if active else ""

        with self._lock:
            self._last_resolution = (img.width, img.height)
            if self._prev_thumb is None:
                diff_pct = 100.0
            else:
                diff_pct = float(np.mean(np.abs(thumb - self._prev_thumb)) / 255.0 * 100.0)

            window_changed = win_title != self._prev_window and bool(win_title)
            visual_changed = diff_pct >= self.diff_threshold_pct

            if window_changed or visual_changed:
                self._prev_thumb = thumb
                self._prev_window = win_title or self._prev_window
                latest_path = self.screenshots_dir / "latest.png"
                img.save(latest_path, format="PNG")
                kind = "window_switch" if window_changed else "screen_change"
                ev = ScreenEvent(
                    timestamp=datetime.now().strftime("%H:%M:%S"),
                    active_window=win_title or "(desktop)",
                    change_pct=diff_pct,
                    kind=kind,
                )
                self._events.append(ev)
                if self.on_change:
                    self.on_change(ev)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            if self.enabled:
                try:
                    self._capture_once()
                except Exception:
                    pass
            self._stop_event.wait(self.interval_seconds)


def register_screen_watcher_tools(registry: ToolRegistry, watcher: ScreenWatcher) -> None:
    """Register tools to inspect recent automatic screen changes or toggle watching."""
    registry.register(
        name="get_screen_changes",
        description="Get the live timeline of recent automatic screen and window changes observed by ASONE.",
        parameters={
            "type": "object",
            "properties": {"limit": {"type": "integer", "description": "Number of recent events (default 8)."}},
        },
        handler=lambda limit=8: {
            "ok": True,
            "enabled": watcher.enabled,
            "events": watcher.recent_events(limit=limit),
        },
    )
