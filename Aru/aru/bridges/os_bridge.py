"""Windows OS & Jarvis Desktop Control Bridge (100% local)."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import psutil
import pyperclip
from PIL import ImageGrab

from aru.config import EXPORTS_DIR


SAFE_APPS = {
    "notepad": "notepad.exe",
    "calc": "calc.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "vscode": "code",
    "code": "code",
    "chrome": "chrome",
    "edge": "msedge",
    "paint": "mspaint.exe",
    "taskmgr": "taskmgr.exe",
}


class OSBridge:
    """Provides safe Windows diagnostics, app launching, volume, clipboard, and OCR screenshots."""

    def system_telemetry(self) -> dict[str, Any]:
        vm = psutil.virtual_memory()
        disk_d = psutil.disk_usage("D:\\") if Path("D:\\").exists() else psutil.disk_usage("C:\\")
        disk_c = psutil.disk_usage("C:\\")
        battery = psutil.sensors_battery()
        top_procs = sorted(
            (
                {
                    "pid": p.info["pid"],
                    "name": p.info["name"],
                    "mem_mb": round((p.info["memory_info"].rss if p.info["memory_info"] else 0) / (1024 * 1024), 1),
                }
                for p in psutil.process_iter(["pid", "name", "memory_info"])
                if p.info["name"]
            ),
            key=lambda x: x["mem_mb"],
            reverse=True,
        )[:6]
        return {
            "cpu_percent": psutil.cpu_percent(interval=0.1),
            "cpu_cores": psutil.cpu_count(logical=True),
            "ram_used_gb": round(vm.used / (1024**3), 2),
            "ram_total_gb": round(vm.total / (1024**3), 2),
            "ram_percent": vm.percent,
            "disk_c_free_gb": round(disk_c.free / (1024**3), 2),
            "disk_d_free_gb": round(disk_d.free / (1024**3), 2),
            "battery_percent": round(battery.percent, 1) if battery else None,
            "power_plugged": battery.power_plugged if battery else None,
            "top_processes": top_procs,
        }

    def launch_app(self, app_name_or_path: str) -> dict[str, Any]:
        key = app_name_or_path.strip().lower()
        target = SAFE_APPS.get(key, app_name_or_path.strip())
        try:
            resolved = shutil.which(target) or target
            if Path(resolved).exists() or key in SAFE_APPS:
                subprocess.Popen([resolved], shell=False)
                return {"ok": True, "launched": resolved}
            os.startfile(target)  # noqa: S606 - explicit user/agent open request
            return {"ok": True, "launched": target}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_clipboard(self) -> str:
        try:
            return pyperclip.paste()
        except Exception:
            return ""

    def set_clipboard(self, text: str) -> dict[str, Any]:
        try:
            pyperclip.copy(text)
            return {"ok": True, "length": len(text)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def set_volume(self, level_percent: int) -> dict[str, Any]:
        level = max(0, min(100, int(level_percent)))
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(level / 100.0, None)
            return {"ok": True, "volume_percent": level}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def capture_screen_and_ocr(self) -> dict[str, Any]:
        EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        out_img = EXPORTS_DIR / f"screen_{int(time.time())}.png"
        try:
            img = ImageGrab.grab()
            img.save(out_img)
        except Exception as exc:
            return {"ok": False, "error": f"Screenshot failed: {exc}"}

        ocr_text = ""
        try:
            from rapidocr import RapidOCR

            engine = RapidOCR()
            res = engine(str(out_img))
            if res and getattr(res, "txts", None):
                ocr_text = "\n".join(res.txts)
            elif isinstance(res, tuple) and res[0]:
                ocr_text = "\n".join(line[1] for line in res[0] if len(line) > 1)
        except Exception:
            ocr_text = ""

        return {"ok": True, "screenshot_path": str(out_img), "ocr_text": ocr_text[:3000]}

    def organize_folder(self, folder_path: str, dry_run: bool = True) -> dict[str, Any]:
        folder = Path(folder_path)
        if not folder.is_dir():
            return {"ok": False, "error": f"Directory not found: {folder}"}
        buckets = {
            "Documents": {".pdf", ".docx", ".doc", ".txt", ".md", ".xlsx", ".csv", ".pptx"},
            "Images": {".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif"},
            "Audio_Video": {".mp3", ".wav", ".m4a", ".mp4", ".mkv", ".mov"},
            "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
            "Code": {".py", ".js", ".ts", ".json", ".yaml", ".yml", ".bat", ".ps1"},
        }
        moves: list[dict[str, str]] = []
        for item in folder.iterdir():
            if not item.is_file():
                continue
            ext = item.suffix.lower()
            target_bucket = next((b for b, exts in buckets.items() if ext in exts), "Other")
            dest = folder / target_bucket / item.name
            moves.append({"src": str(item), "dest": str(dest), "bucket": target_bucket})
            if not dry_run:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(item), str(dest))
        return {"ok": True, "dry_run": dry_run, "planned_or_moved": len(moves), "items": moves[:50]}
