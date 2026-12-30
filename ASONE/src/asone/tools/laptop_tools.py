"""Full Windows laptop control: files, applications, windows, clipboard, and system info."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pygetwindow as gw
import pyperclip

from asone.safety import SafetyGate
from asone.tools.registry import ToolRegistry


COMMON_ALIASES: dict[str, str] = {
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "edge": "msedge.exe",
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "vscode": "code",
    "vs code": "code",
    "terminal": "wt.exe",
    "powershell": "powershell.exe",
    "cmd": "cmd.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
}


def resolve_user_path(raw_path: str) -> Path:
    """Resolve user-friendly paths including Desktop, Downloads, Documents, and ~."""
    text = raw_path.strip()
    home = Path.home()
    shortcuts = {
        "desktop": home / "Desktop",
        "downloads": home / "Downloads",
        "documents": home / "Documents",
        "pictures": home / "Pictures",
        "home": home,
        "scratch": home / ".gemini" / "antigravity" / "scratch",
    }
    lower = text.lower()
    for prefix, target in shortcuts.items():
        if lower == prefix:
            return target
        if lower.startswith(prefix + "/") or lower.startswith(prefix + "\\"):
            return target / text[len(prefix) + 1 :]
    expanded = os.path.expandvars(os.path.expanduser(text))
    return Path(expanded).resolve()


def _find_start_menu_shortcuts() -> list[dict[str, str]]:
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    found: list[dict[str, str]] = []
    for root in roots:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            found.append({"name": lnk.stem, "path": str(lnk)})
    return found


def register_laptop_tools(registry: ToolRegistry, safety: SafetyGate) -> None:
    """Register file-system, application-launcher, window, clipboard, and system tools."""

    def fs_list_dir(path: str = "home", pattern: str = "*", recursive: bool = False, max_items: int = 80) -> dict[str, Any]:
        target = resolve_user_path(path)
        if not target.exists():
            return {"ok": False, "error": f"Path does not exist: {target}"}
        if not target.is_dir():
            return {"ok": False, "error": f"Not a directory: {target}"}
        iterator = target.rglob(pattern) if recursive else target.glob(pattern)
        items = []
        for idx, entry in enumerate(iterator):
            if idx >= max_items:
                break
            try:
                size = entry.stat().st_size if entry.is_file() else None
            except OSError:
                size = None
            items.append(
                {
                    "name": entry.name,
                    "path": str(entry),
                    "type": "dir" if entry.is_dir() else "file",
                    "size_bytes": size,
                }
            )
        return {"ok": True, "directory": str(target), "count": len(items), "items": items}

    def fs_read_file(path: str, start_line: int = 1, max_lines: int = 200) -> dict[str, Any]:
        target = resolve_user_path(path)
        if not target.exists() or not target.is_file():
            return {"ok": False, "error": f"File not found: {target}"}
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start_idx = max(start_line - 1, 0)
        end_idx = start_idx + max(1, min(max_lines, 500))
        sliced = lines[start_idx:end_idx]
        return {
            "ok": True,
            "path": str(target),
            "total_lines": len(lines),
            "start_line": start_idx + 1,
            "content": "\n".join(sliced),
        }

    def fs_write_file(path: str, content: str, append: bool = False) -> dict[str, Any]:
        target = resolve_user_path(path)
        action_desc = "Append to" if append else ("Overwrite" if target.exists() else "Create")
        if not safety.confirm(f"{action_desc} file '{target}' ({len(content)} chars)"):
            return {"ok": False, "cancelled": True}
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with target.open(mode, encoding="utf-8") as fh:
            fh.write(content)
        return {"ok": True, "path": str(target), "bytes": len(content.encode("utf-8"))}

    def fs_search_files(root: str = "home", query: str = "", max_results: int = 30) -> dict[str, Any]:
        base = resolve_user_path(root)
        if not base.exists():
            return {"ok": False, "error": f"Root does not exist: {base}"}
        q = query.strip().lower()
        matches = []
        for entry in base.rglob("*"):
            if q and q not in entry.name.lower():
                continue
            matches.append({"name": entry.name, "path": str(entry), "type": "dir" if entry.is_dir() else "file"})
            if len(matches) >= max_results:
                break
        return {"ok": True, "root": str(base), "matches": matches}

    def fs_manage(action: str, src: str, dst: str | None = None) -> dict[str, Any]:
        act = action.strip().lower()
        src_path = resolve_user_path(src)
        if act == "mkdir":
            src_path.mkdir(parents=True, exist_ok=True)
            return {"ok": True, "created": str(src_path)}
        if not src_path.exists():
            return {"ok": False, "error": f"Source not found: {src_path}"}
        if act in {"copy", "move", "rename"}:
            if not dst:
                return {"ok": False, "error": "dst is required for copy/move/rename."}
            dst_path = resolve_user_path(dst)
            if not safety.confirm(f"{act.upper()} '{src_path}' -> '{dst_path}'"):
                return {"ok": False, "cancelled": True}
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            if act == "copy":
                if src_path.is_dir():
                    shutil.copytree(src_path, dst_path, dirs_exist_ok=True)
                else:
                    shutil.copy2(src_path, dst_path)
            else:
                shutil.move(str(src_path), str(dst_path))
            return {"ok": True, "action": act, "src": str(src_path), "dst": str(dst_path)}
        if act == "delete":
            if not safety.confirm(f"PERMANENTLY DELETE '{src_path}'"):
                return {"ok": False, "cancelled": True}
            if src_path.is_dir():
                shutil.rmtree(src_path)
            else:
                src_path.unlink()
            return {"ok": True, "deleted": str(src_path)}
        return {"ok": False, "error": f"Unsupported fs_manage action: {act}"}

    def app_list_installed(filter_text: str = "") -> dict[str, Any]:
        q = filter_text.strip().lower()
        apps = [a for a in _find_start_menu_shortcuts() if not q or q in a["name"].lower()]
        apps.sort(key=lambda x: x["name"].lower())
        return {"ok": True, "count": len(apps), "apps": apps[:60]}

    def app_launch(app_name_or_path: str, args: str = "") -> dict[str, Any]:
        raw = app_name_or_path.strip()
        if not raw:
            return {"ok": False, "error": "app_name_or_path cannot be empty."}
        if not safety.confirm(f"Launch application '{raw}' {args}".strip()):
            return {"ok": False, "cancelled": True}

        target = COMMON_ALIASES.get(raw.lower(), raw)
        if target.startswith(("http://", "https://", "ms-")):
            os.startfile(target)  # type: ignore[attr-defined]
            return {"ok": True, "launched": target}

        resolved_path = Path(os.path.expandvars(os.path.expanduser(target)))
        if resolved_path.exists():
            os.startfile(str(resolved_path))  # type: ignore[attr-defined]
            return {"ok": True, "launched": str(resolved_path)}

        if shutil.which(target):
            cmd = [target] + ([args] if args else [])
            subprocess.Popen(cmd, shell=False)
            return {"ok": True, "launched": target}

        shortcuts = _find_start_menu_shortcuts()
        exact = [s for s in shortcuts if s["name"].lower() == raw.lower()]
        partial = [s for s in shortcuts if raw.lower() in s["name"].lower()]
        match = (exact or partial or [None])[0]
        if match:
            os.startfile(match["path"])  # type: ignore[attr-defined]
            return {"ok": True, "launched": match["name"], "shortcut": match["path"]}

        return {"ok": False, "error": f"Could not find application '{raw}'."}

    def win_list_windows() -> dict[str, Any]:
        wins = []
        active = gw.getActiveWindow()
        active_title = active.title if active else ""
        for w in gw.getAllWindows():
            if not w.title.strip():
                continue
            wins.append(
                {
                    "title": w.title,
                    "active": w.title == active_title,
                    "minimized": w.isMinimized,
                    "maximized": w.isMaximized,
                    "bounds": {"x": w.left, "y": w.top, "width": w.width, "height": w.height},
                }
            )
        return {"ok": True, "windows": wins[:40]}

    def win_control(action: str, title_query: str) -> dict[str, Any]:
        act = action.strip().lower()
        matches = [w for w in gw.getAllWindows() if title_query.lower() in w.title.lower()]
        if not matches:
            return {"ok": False, "error": f"No window matching '{title_query}'."}
        win = matches[0]
        if act == "close" and not safety.confirm(f"Close window '{win.title}'"):
            return {"ok": False, "cancelled": True}
        if act == "focus":
            if win.isMinimized:
                win.restore()
            win.activate()
        elif act == "minimize":
            win.minimize()
        elif act == "maximize":
            win.maximize()
        elif act == "restore":
            win.restore()
        elif act == "close":
            win.close()
        else:
            return {"ok": False, "error": f"Unsupported window action '{act}'."}
        return {"ok": True, "action": act, "window": win.title}

    def clipboard_get() -> dict[str, Any]:
        return {"ok": True, "text": pyperclip.paste()}

    def clipboard_set(text: str) -> dict[str, Any]:
        pyperclip.copy(text)
        return {"ok": True, "length": len(text)}

    def system_info() -> dict[str, Any]:
        ps = (
            "$os = Get-CimInstance Win32_OperatingSystem; "
            "$disk = Get-PSDrive C; "
            "$bat = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue; "
            "Write-Output \"FreeRAM_GB=$([math]::Round($os.FreePhysicalMemory/1MB,2))\"; "
            "Write-Output \"FreeDiskC_GB=$([math]::Round($disk.Free/1GB,1))\"; "
            "if ($bat) { Write-Output \"Battery=$($bat.EstimatedChargeRemaining)%\" }"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=10)
        active = gw.getActiveWindow()
        return {
            "ok": True,
            "active_window": active.title if active else "",
            "metrics": res.stdout.strip().splitlines(),
        }

    def run_powershell(command: str) -> dict[str, Any]:
        if not safety.confirm(f"Run PowerShell command on laptop:\n{command}"):
            return {"ok": False, "cancelled": True}
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return {
            "ok": res.returncode == 0,
            "returncode": res.returncode,
            "stdout": res.stdout[:8000],
            "stderr": res.stderr[:4000],
        }

    registry.register(
        name="fs_list_dir",
        description="List files and folders on the laptop. Supports shortcuts: 'desktop', 'downloads', 'documents', 'home', 'scratch'.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "pattern": {"type": "string"},
                "recursive": {"type": "boolean"},
                "max_items": {"type": "integer"},
            },
        },
        handler=fs_list_dir,
    )
    registry.register(
        name="fs_read_file",
        description="Read text/code from a file on the laptop.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer"},
                "max_lines": {"type": "integer"},
            },
            "required": ["path"],
        },
        handler=fs_read_file,
    )
    registry.register(
        name="fs_write_file",
        description="Create, overwrite, or append to a file on the laptop.",
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "append": {"type": "boolean"},
            },
            "required": ["path", "content"],
        },
        handler=fs_write_file,
    )
    registry.register(
        name="fs_search_files",
        description="Search for files or folders by name inside a directory (e.g. 'desktop', 'documents', 'C:\\\\Users').",
        parameters={
            "type": "object",
            "properties": {
                "root": {"type": "string"},
                "query": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": ["query"],
        },
        handler=fs_search_files,
    )
    registry.register(
        name="fs_manage",
        description="Create directory, copy, move, rename, or delete files/folders.",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["mkdir", "copy", "move", "rename", "delete"]},
                "src": {"type": "string"},
                "dst": {"type": "string"},
            },
            "required": ["action", "src"],
        },
        handler=fs_manage,
    )
    registry.register(
        name="app_list_installed",
        description="Search installed Windows applications from the Start Menu.",
        parameters={
            "type": "object",
            "properties": {"filter_text": {"type": "string"}},
        },
        handler=app_list_installed,
    )
    registry.register(
        name="app_launch",
        description="Open/launch any Windows application by name or path (e.g. 'chrome', 'notepad', 'vscode', 'spotify', 'explorer').",
        parameters={
            "type": "object",
            "properties": {
                "app_name_or_path": {"type": "string"},
                "args": {"type": "string"},
            },
            "required": ["app_name_or_path"],
        },
        handler=app_launch,
    )
    registry.register(
        name="win_list_windows",
        description="List currently open desktop windows with their titles and screen coordinates.",
        parameters={"type": "object", "properties": {}},
        handler=win_list_windows,
    )
    registry.register(
        name="win_control",
        description="Focus, minimize, maximize, restore, or close an open application window by partial title.",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["focus", "minimize", "maximize", "restore", "close"]},
                "title_query": {"type": "string"},
            },
            "required": ["action", "title_query"],
        },
        handler=win_control,
    )
    registry.register(
        name="clipboard_get",
        description="Read current text from the Windows clipboard.",
        parameters={"type": "object", "properties": {}},
        handler=clipboard_get,
    )
    registry.register(
        name="clipboard_set",
        description="Copy text to the Windows clipboard.",
        parameters={
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        handler=clipboard_set,
    )
    registry.register(
        name="system_info",
        description="Check laptop battery, free RAM, free C: drive space, and active window.",
        parameters={"type": "object", "properties": {}},
        handler=system_info,
    )
    registry.register(
        name="run_powershell",
        description="Run a PowerShell command on Windows for advanced laptop automation.",
        parameters={
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
        handler=run_powershell,
    )
