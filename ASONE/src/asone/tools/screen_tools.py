"""Screen capture, Qwen-VL screen vision, and Windows desktop/browser control tools."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import webbrowser
from pathlib import Path
from typing import Any

import httpx
import mss
import pyautogui
import pygetwindow as gw
from PIL import Image

from asone.config import Settings
from asone.safety import SafetyGate
from asone.tools.registry import ToolRegistry


pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.2


def _capture_to_file(output_path: Path, monitor_index: int = 1) -> dict[str, Any]:
    with mss.mss() as sct:
        monitors = sct.monitors
        idx = monitor_index if 0 <= monitor_index < len(monitors) else 1
        raw = sct.grab(monitors[idx])
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG")
    active = gw.getActiveWindow()
    active_title = active.title if active else ""
    return {
        "path": str(output_path),
        "width": img.width,
        "height": img.height,
        "active_window": active_title,
    }


def register_screen_tools(registry: ToolRegistry, settings: Settings, safety: SafetyGate) -> None:
    """Register screen inspection, browser/app launching, and GUI control tools."""

    def capture_screen(monitor_index: int = 1) -> dict[str, Any]:
        info = _capture_to_file(settings.screenshots_dir / "latest.png", monitor_index=monitor_index)
        return {"ok": True, **info}

    def inspect_screen(question: str = "Describe what is currently on the screen and any visible UI elements.") -> dict[str, Any]:
        shot_info = _capture_to_file(settings.screenshots_dir / "latest.png")
        img_b64 = base64.b64encode(Path(shot_info["path"]).read_bytes()).decode("ascii")

        payload = {
            "model": settings.vision_model,
            "messages": [
                {
                    "role": "user",
                    "content": (
                        f"Active window: {shot_info['active_window'] or 'Unknown'}. "
                        f"Screen size: {shot_info['width']}x{shot_info['height']}.\n{question}"
                    ),
                    "images": [img_b64],
                }
            ],
            "stream": False,
        }
        with httpx.Client(timeout=120.0) as client:
            resp = client.post(f"{settings.ollama_host}/api/chat", json=payload)
            resp.raise_for_status()
            data = resp.json()
        return {
            "ok": True,
            "vision_model": settings.vision_model,
            **shot_info,
            "analysis": (data.get("message", {}).get("content") or "").strip(),
        }

    def open_url_or_app(target: str) -> dict[str, Any]:
        clean = target.strip()
        if not clean:
            return {"ok": False, "error": "Target cannot be empty."}
        if not safety.confirm(f"Open '{clean}' on your screen"):
            return {"ok": False, "cancelled": True}

        if clean.startswith(("http://", "https://")):
            webbrowser.open(clean)
            return {"ok": True, "opened_url": clean}

        os.startfile(clean)  # type: ignore[attr-defined]
        return {"ok": True, "launched": clean}

    def desktop_action(
        action: str,
        x: int | None = None,
        y: int | None = None,
        text: str | None = None,
        keys: list[str] | None = None,
        scroll_amount: int = 0,
    ) -> dict[str, Any]:
        act = action.strip().lower()
        summary = f"Desktop UI action '{act}' (x={x}, y={y}, text={text!r}, keys={keys}, scroll={scroll_amount})"
        if not safety.confirm(summary):
            return {"ok": False, "cancelled": True}

        if act == "click":
            if x is None or y is None:
                return {"ok": False, "error": "x and y are required for click."}
            pyautogui.click(x, y)
        elif act == "double_click":
            if x is None or y is None:
                return {"ok": False, "error": "x and y are required for double_click."}
            pyautogui.doubleClick(x, y)
        elif act == "move":
            if x is None or y is None:
                return {"ok": False, "error": "x and y are required for move."}
            pyautogui.moveTo(x, y)
        elif act == "type":
            if not text:
                return {"ok": False, "error": "text is required for type."}
            pyautogui.write(text, interval=0.02)
        elif act == "hotkey":
            if not keys:
                return {"ok": False, "error": "keys list is required for hotkey."}
            pyautogui.hotkey(*keys)
        elif act == "scroll":
            pyautogui.scroll(scroll_amount)
        else:
            return {"ok": False, "error": f"Unsupported action '{act}'."}

        return {"ok": True, "action": act}

    def inspect_ui_elements(max_elements: int = 40) -> dict[str, Any]:
        """Return clickable UI controls (name, type, center x/y) in the active Windows window."""
        ps = rf"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FocusedElement
if (-not $root) {{ exit 0 }}
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
while ($root -and $walker.GetParent($root) -and $walker.GetParent($root) -ne [System.Windows.Automation.AutomationElement]::RootElement) {{
    $root = $walker.GetParent($root)
}}
$cond = [System.Windows.Automation.Condition]::TrueCondition
$all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$out = @()
foreach ($el in $all) {{
    $name = $el.Current.Name
    $rect = $el.Current.BoundingRectangle
    if ($name -and -not [double]::IsInfinity($rect.Width) -and $rect.Width -gt 4 -and $rect.Height -gt 4) {{
        $out += [PSCustomObject]@{{
            name = $name
            type = $el.Current.ControlType.ProgrammaticName -replace '^ControlType\.', ''
            x = [int]($rect.Left + $rect.Width / 2)
            y = [int]($rect.Top + $rect.Height / 2)
        }}
        if ($out.Count -ge {int(max(5, min(max_elements, 80)))}) {{ break }}
    }}
}}
$out | ConvertTo-Json -Compress
"""
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=10)
        raw = res.stdout.strip()
        if not raw:
            return {"ok": True, "elements": []}
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            parsed = [parsed]
        return {"ok": True, "elements": parsed}

    registry.register(
        name="capture_screen",
        description="Take a screenshot of the current Windows screen and return its file path, size, and active window title.",
        parameters={
            "type": "object",
            "properties": {"monitor_index": {"type": "integer", "description": "Monitor index (default 1 = primary)."}},
        },
        handler=capture_screen,
    )
    registry.register(
        name="inspect_screen",
        description="Capture the current screen and analyze it using ASONE's local Qwen-VL vision model.",
        parameters={
            "type": "object",
            "properties": {"question": {"type": "string", "description": "What to look for or read on the screen."}},
        },
        handler=inspect_screen,
    )
    registry.register(
        name="open_url_or_app",
        description="Open a website URL (including social media) in the default browser or launch a Windows app.",
        parameters={
            "type": "object",
            "properties": {"target": {"type": "string", "description": "Full https:// URL or Windows app/file path."}},
            "required": ["target"],
        },
        handler=open_url_or_app,
    )
    registry.register(
        name="inspect_ui_elements",
        description="Get exact clickable UI button/input names and (x, y) center coordinates from the active Windows window.",
        parameters={
            "type": "object",
            "properties": {"max_elements": {"type": "integer", "description": "Max UI elements to return (default 40)."}},
        },
        handler=inspect_ui_elements,
    )
    registry.register(
        name="desktop_action",
        description="Control mouse and keyboard on screen (click, double_click, move, type, hotkey, scroll). Always confirm with user.",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["click", "double_click", "move", "type", "hotkey", "scroll"]},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "text": {"type": "string"},
                "keys": {"type": "array", "items": {"type": "string"}},
                "scroll_amount": {"type": "integer"},
            },
            "required": ["action"],
        },
        handler=desktop_action,
    )
