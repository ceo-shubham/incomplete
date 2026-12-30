"""Windows Executor extension supporting native `open` and cursor dictation."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
import webbrowser
from pathlib import Path

from freefall.act.events import OSEvent
from freefall.act.executor import ExecResult, Executor
from freefall.commands import Command
from freefall.types import Frame

APP_ALIASES: dict[str, str] = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "files": "explorer.exe",
    "downloads": str(Path.home() / "Downloads"),
    "desktop": str(Path.home() / "Desktop"),
    "documents": str(Path.home() / "Documents"),
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "settings": "ms-settings:",
    "task manager": "taskmgr.exe",
    "control panel": "control.exe",
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "skydive": "http://localhost:8082",
    "skydive dashboard": "http://localhost:8082",
    "skydive network": "http://localhost:8082",
}

COMMON_EXES: dict[str, tuple[Path, ...]] = {
    "chrome.exe": (
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ),
    "msedge.exe": (
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ),
    "code": (
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe",
        Path(r"C:\Program Files\Microsoft VS Code\Code.exe"),
    ),
}

START_MENU_DIRS = [
    Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
]


def resolve_windows_target(name: str) -> str | None:
    """Resolve an app name, folder, Start Menu shortcut, or URL safely (no shell eval)."""
    raw = name.strip()
    if not raw:
        return None
    low = raw.lower()
    if low.startswith(("http://", "https://", "ms-settings:")):
        return raw
    if low in APP_ALIASES:
        mapped = APP_ALIASES[low]
        if mapped.startswith(("http://", "https://", "ms-settings:")) or Path(mapped).exists():
            return mapped
        for candidate in COMMON_EXES.get(mapped.lower(), ()):
            if candidate.exists():
                return str(candidate)
        if found := shutil.which(mapped):
            return found
        return mapped
    if found := shutil.which(raw) or shutil.which(raw + ".exe"):
        return found
    for root in START_MENU_DIRS:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            if low in lnk.stem.lower():
                return str(lnk)
    # Common browser install locations
    for candidate in (
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ):
        if low in candidate.stem.lower() and candidate.exists():
            return str(candidate)
    return None


def launch_windows_target(name: str) -> tuple[bool, str]:
    """Open an app, folder, shortcut, or URL on Windows without shell=True."""
    target = resolve_windows_target(name)
    if not target:
        return False, f"could not find Windows app or target {name!r}; try pressing win and typing {name!r}"
    if target.startswith(("http://", "https://")):
        webbrowser.open(target)
        return True, f"opened {target}"
    try:
        if target.endswith(".lnk") or target.startswith("ms-settings:") or Path(target).is_dir():
            os.startfile(target)  # noqa: S606 - validated local shortcut/folder/ms-settings
        else:
            subprocess.Popen([target], close_fds=True)
        return True, f"launched {target}"
    except OSError as exc:
        try:
            os.startfile(target)  # noqa: S606
            return True, f"opened {target}"
        except OSError:
            return False, f"failed to open {name!r}: {exc}"


class WindowsCompanionExecutor(Executor):
    """Extends Freefall's Executor with safe Windows `open` support."""

    async def execute(self, cmd: Command, frame: Frame | None) -> ExecResult:
        if cmd.verb == "open":
            res = ExecResult(cmd)
            if not self.live:
                res.posted_t = self.clock.now()
                res.injected = False
                return res
            ok, msg = launch_windows_target(cmd.args["text"])
            res.posted_t = self.clock.now()
            res.injected = ok
            if not ok:
                res.error = msg
            else:
                time.sleep(0.35)
            return res
        return await super().execute(cmd, frame)


def type_text_at_cursor(text: str) -> None:
    """Type clean text at the current Windows cursor position tagged with OUR_TAG."""
    from freefall.act.windows import WindowsBackend

    backend = WindowsBackend()
    backend.post(OSEvent("type", text=text))
