"""Windows Right-Alt Voice & Screen Agent Companion powered by Freefall + local Ollama & Whisper."""

from __future__ import annotations

import argparse
import asyncio
from contextlib import aclosing
import ctypes
from datetime import datetime
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.request
import webbrowser

import httpx
from PIL import Image, ImageDraw
import pystray
import uvicorn

from freefall._win32 import ensure_dpi_aware
from freefall.act.backend import make_input_backend
from freefall.act.interrupt import UserInputMonitor
from freefall.audio.sources import mic_chunks
from freefall.audio.stt import make_stt
from freefall.audio.utterance import clean_transcript, heard_speech
from freefall.audio.vad import EnergyVAD
from freefall.brain import Brain, BrainConfig
from freefall.capture.backends import make_backend
from freefall.capture.capturer import Capturer
from freefall.capture.displays import cursor_position, pick_display
from freefall.capture.gate import ChangeGate
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.config import Config, load_config, split_spec
from freefall.decide import get_decider
from freefall.providers import get_provider
from freefall.providers._http import aclose_all
from freefall.safety import KillSwitch, SafetyGate
from freefall.tasks import TaskStore
from freefall.telemetry import Telemetry

from command_router import match_instant_open, route_utterance, strip_wake_prefix
from dashboard_server import create_dashboard_app
from hotkey_win import RightAltHotkeyListener, RightAltStateMachine, VK_RMENU
from top_pill import TopStatusPill
from win_executor import WindowsCompanionExecutor, launch_windows_target, resolve_windows_target, type_text_at_cursor

SINGLE_INSTANCE_PORT = 48179
STT_HOST = "127.0.0.1"
STT_PORT = 8178
DASHBOARD_HOST = "127.0.0.1"
DASHBOARD_PORT = 8787
DASHBOARD_URL = f"http://{DASHBOARD_HOST}:{DASHBOARD_PORT}"
SKYDIVE_NET_UI_URL = "http://localhost:8082"
SKYDIVE_NET_START_BAT = Path(r"C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-local\start-skydive.bat")
APP_DIR = Path(__file__).resolve().parent
ICON_PATH = APP_DIR / "skydive.ico"
STARTUP_VBS = (
    Path(os.environ.get("APPDATA", ""))
    / "Microsoft"
    / "Windows"
    / "Start Menu"
    / "Programs"
    / "Startup"
    / "Skydive-Voice-Agent.vbs"
)


def _ensure_stdio() -> None:
    """pythonw.exe runs with sys.stdout/stderr = None; redirect to a small local log file."""
    log_path = APP_DIR / "companion.log"
    if sys.stdout is None or sys.stderr is None:
        try:
            if log_path.exists() and log_path.stat().st_size > 1_000_000:
                log_path.write_text("", encoding="utf-8")
            fh = open(log_path, "a", encoding="utf-8", buffering=1)
        except Exception:
            fh = open(os.devnull, "w", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = fh
        if sys.stderr is None:
            sys.stderr = fh


def is_autostart_enabled() -> bool:
    return STARTUP_VBS.exists()


def ensure_local_stt_running() -> subprocess.Popen | None:
    """Start local faster-whisper HTTP server on 127.0.0.1:8178 if not already up."""
    try:
        with urllib.request.urlopen(f"http://{STT_HOST}:{STT_PORT}/health", timeout=1.0) as r:
            if r.status == 200:
                return None
    except Exception:
        pass

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        [sys.executable, str(APP_DIR / "stt_server.py"), "--host", STT_HOST, "--port", str(STT_PORT)],
        cwd=str(APP_DIR),
        creationflags=flags,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 25.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(f"http://{STT_HOST}:{STT_PORT}/health", timeout=0.8) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.3)
    return proc


async def warmup_ollama(cfg: Config) -> None:
    """Start Ollama, pin local vision model in VRAM forever, and pre-warm prompt KV cache."""
    from freefall.brain.prompt import _platform_prompt

    vendor, model = split_spec(cfg.provider)
    if vendor != "ollama":
        return
    base = cfg.base_url_unchecked("ollama").removesuffix("/v1")
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(2.0, connect=1.0)) as client:
            await client.get(f"{base}/api/tags")
    except Exception:
        ollama_exe = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        if ollama_exe.exists():
            try:
                subprocess.Popen(
                    [str(ollama_exe), "serve"],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                )
                await asyncio.sleep(2.5)
            except Exception:
                pass
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(30.0, connect=2.0)) as client:
            await client.post(
                f"{base}/api/chat",
                json={
                    "model": model,
                    "stream": False,
                    "think": False,
                    "keep_alive": -1,
                    "options": {"num_predict": 1, "temperature": 0.1},
                    "messages": [
                        {"role": "system", "content": _platform_prompt("windows")},
                        {"role": "user", "content": "ready"},
                    ],
                },
            )
    except Exception:
        pass


class MicRecorder:
    """Thread-safe push-to-talk 16kHz mono PCM16 microphone recorder."""

    def __init__(self, rate: int = 16000) -> None:
        self.rate = rate
        self._lock = threading.Lock()
        self._stream = None
        self._chunks: list[bytes] = []
        self._active = False

    def start(self) -> None:
        import sounddevice as sd

        with self._lock:
            if self._active:
                return
            self._chunks = []
            self._active = True

            def callback(indata, _frames, _time_info, _status):
                with self._lock:
                    if self._active:
                        self._chunks.append(bytes(indata))

            self._stream = sd.RawInputStream(
                samplerate=self.rate,
                channels=1,
                dtype="int16",
                blocksize=self.rate * 30 // 1000,
                callback=callback,
            )
            self._stream.start()

    def stop(self) -> bytes:
        with self._lock:
            self._active = False
            stream = self._stream
            self._stream = None
            data = b"".join(self._chunks)
            self._chunks = []
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        return data


class CompanionController:
    """Owns the asyncio brain worker thread, voice pipeline, task queue, and Right-Alt hook."""

    def __init__(self, ui_callback) -> None:
        self.ui_callback = ui_callback
        self.cfg = load_config()
        self.recorder = MicRecorder(16000)
        self.loop = asyncio.new_event_loop()
        self._worker_thread = threading.Thread(target=self._run_loop, name="skydive-worker", daemon=True)
        self._task_queue: asyncio.Queue[str] | None = None
        self._pending_texts: list[str] = []
        self._pending_lock = threading.Lock()

        self.active_brain: Brain | None = None
        self.active_killswitch: KillSwitch | None = None
        self.is_working = False
        self.handsfree = False
        self._handsfree_task: asyncio.Task | None = None
        self._stt_proc: subprocess.Popen | None = None

        # User-tunable options (synced with Web Dashboard)
        self.live_mode = True
        self.split_chains = True
        self.busy_behavior = "steer"  # steer | queue | dictate | text_box

        # Observable dashboard & top-pill state
        self._state_lock = threading.Lock()
        self._status_text = "Starting..."
        self._pill_state = "idle"
        self._active_task = ""
        self._last_transcript = ""
        self._logs: list[str] = []

        self._dash_server: uvicorn.Server | None = None
        self._dash_thread: threading.Thread | None = None

        self.hotkey = RightAltHotkeyListener(
            RightAltStateMachine(
                on_ptt_start=self._on_ptt_start,
                on_ptt_stop=self._on_ptt_stop,
                on_ptt_cancel=self._on_ptt_cancel,
                on_toggle_handsfree=self._on_toggle_handsfree,
            ),
            consume_right_alt=True,
        )

    def start(self) -> None:
        self._stt_proc = ensure_local_stt_running()
        self._start_dashboard_server()
        self._worker_thread.start()
        self.hotkey.start()
        if self.hotkey.error:
            self.emit("log", f"Warning: {self.hotkey.error}")
            self.set_pill("Hotkey warning (check dashboard)", "error", auto_hide_ms=4000)
        else:
            self.emit("log", "Right-Alt voice hotkey active (Left Alt untouched for Hex).")
            self.set_pill("Skydive Ready • Hold Right Alt", "idle", badge="Background", auto_hide_ms=2600)
        self.emit("status", "Idle (Hold Right Alt)")

    def _start_dashboard_server(self) -> None:
        app = create_dashboard_app(self)
        config = uvicorn.Config(
            app,
            host=DASHBOARD_HOST,
            port=DASHBOARD_PORT,
            log_level="warning",
            log_config=None,
        )
        self._dash_server = uvicorn.Server(config)
        self._dash_server.install_signal_handlers = lambda: None
        self._dash_thread = threading.Thread(
            target=self._dash_server.run, name="skydive-dashboard", daemon=True
        )
        self._dash_thread.start()
        self.emit("log", f"Dashboard ready at {DASHBOARD_URL}")

    def stop(self) -> None:
        self.hotkey.stop()
        if self.active_killswitch is not None:
            self.active_killswitch.trigger("exit")
        if self._dash_server is not None:
            self._dash_server.should_exit = True
        if self.loop.is_running():
            self.loop.call_soon_threadsafe(self._shutdown_async)
        self._worker_thread.join(timeout=3.0)
        if self._dash_thread is not None and self._dash_thread.is_alive():
            self._dash_thread.join(timeout=2.0)
        if self._stt_proc is not None and self._stt_proc.poll() is None:
            try:
                self._stt_proc.terminate()
                self._stt_proc.wait(timeout=2.0)
            except Exception:
                pass

    def _shutdown_async(self) -> None:
        if self._handsfree_task and not self._handsfree_task.done():
            self._handsfree_task.cancel()
        self.loop.stop()

    def emit(self, kind: str, data) -> None:
        with self._state_lock:
            if kind == "status":
                self._status_text = str(data)
            elif kind == "log":
                stamp = datetime.now().strftime("%H:%M:%S")
                self._logs.append(f"[{stamp}] {data}")
                if len(self._logs) > 250:
                    del self._logs[:-250]
            elif kind == "transcript":
                self._last_transcript = str(data)
            elif kind == "pill":
                _, st, _, _ = data
                self._pill_state = str(st)
            elif kind == "hide_pill":
                self._pill_state = "idle"
            elif kind == "active_task":
                self._active_task = str(data)
        self.ui_callback(kind, data)

    def set_pill(
        self, text: str, state: str, *, badge: str = "", auto_hide_ms: int | None = None
    ) -> None:
        self.emit("pill", (text, state, badge, auto_hide_ms))

    def hide_pill(self) -> None:
        self.emit("hide_pill", None)

    def _queue_badge(self) -> str:
        with self._pending_lock:
            n = len(self._pending_texts)
        return f"+{n} queued" if n > 0 else "R-Alt = +task"

    def _show_working_pill(self, prefix: str = "Working") -> None:
        with self._state_lock:
            task = self._active_task
        label = f"{prefix}: {task}" if task else f"{prefix}..."
        self.set_pill(label, "working", badge=self._queue_badge())

    def _show_idle_pill(self) -> None:
        if self.handsfree:
            self.set_pill('Hands-Free • Say "Skydive..."', "handsfree", badge="2x R-Alt = off")
        else:
            self.hide_pill()

    def snapshot(self) -> dict[str, object]:
        with self._state_lock:
            status = self._status_text
            pill_state = self._pill_state
            active_task = self._active_task
            last_transcript = self._last_transcript
            logs = list(self._logs)
        with self._pending_lock:
            queue_copy = list(self._pending_texts)
        return {
            "status": status,
            "pill_state": pill_state,
            "is_working": self.is_working,
            "handsfree": self.handsfree,
            "live_mode": self.live_mode,
            "split_chains": self.split_chains,
            "busy_behavior": self.busy_behavior,
            "queue": queue_copy,
            "logs": logs,
            "active_task": active_task,
            "last_transcript": last_transcript,
            "autostart_enabled": is_autostart_enabled(),
            "provider": self.cfg.provider,
            "stt": self.cfg.stt,
        }

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._task_queue = asyncio.Queue()
        self.loop.create_task(warmup_ollama(self.cfg))
        self.loop.create_task(self._queue_runner())
        try:
            self.loop.run_forever()
        finally:
            pending = asyncio.all_tasks(self.loop)
            for task in pending:
                task.cancel()
            if pending:
                self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self.loop.run_until_complete(aclose_all())
            self.loop.close()

    # ------------------------------------------------------------------ Hotkey
    def _on_ptt_start(self) -> None:
        if self.is_working and self.active_brain is not None:
            self.loop.call_soon_threadsafe(self.active_brain.pause_for_voice)
            self.emit("status", "Paused (Recording Right Alt...)")
            mode_badge = "Queue" if self.busy_behavior == "queue" else "Extra task"
            self.set_pill("Paused • Speak extra task...", "paused", badge=mode_badge)
        else:
            self.emit("status", "Recording (Right Alt)...")
            self.set_pill("Skydive Listening...", "recording", badge="Right Alt")
        try:
            self.recorder.start()
        except Exception as exc:
            self.emit("log", f"Mic error: {exc}")
            if self.is_working and self.active_brain is not None:
                self.loop.call_soon_threadsafe(self.active_brain.resume_after_voice)
                self.emit("status", "Working...")
                self._show_working_pill()
            else:
                self.emit("status", "Idle (Hold Right Alt)")
                self.set_pill(f"Mic error: {exc}", "error", auto_hide_ms=3000)

    def _on_ptt_stop(self) -> None:
        pcm = self.recorder.stop()
        if not pcm or not heard_speech(pcm, 16000):
            if self.is_working and self.active_brain is not None:
                self.loop.call_soon_threadsafe(self.active_brain.resume_after_voice)
                self.emit("status", "Working...")
                self._show_working_pill()
            else:
                self.emit("status", "Hands-Free Listening" if self.handsfree else "Idle (Hold Right Alt)")
                self._show_idle_pill()
            return
        self.emit("status", "Transcribing...")
        self.set_pill("Understanding speech...", "transcribing")
        self.loop.call_soon_threadsafe(lambda: asyncio.create_task(self._transcribe_and_route(pcm, 16000)))

    def _on_ptt_cancel(self) -> None:
        self.recorder.stop()
        if self.is_working and self.active_brain is not None:
            self.loop.call_soon_threadsafe(self.active_brain.resume_after_voice)
            self.emit("status", "Working...")
            self._show_working_pill()

    def _on_toggle_handsfree(self) -> None:
        self.loop.call_soon_threadsafe(self._toggle_handsfree_async)

    def _toggle_handsfree_async(self) -> None:
        self.recorder.stop()
        if self.is_working and self.active_brain is not None:
            self.active_brain.resume_after_voice()
        self.handsfree = not self.handsfree
        self.emit("handsfree", self.handsfree)
        if self.handsfree:
            if self._handsfree_task and not self._handsfree_task.done():
                self._handsfree_task.cancel()
            self.emit("log", "Hands-Free mode ON (say 'Skydive ...'; double-tap Right Alt to turn off).")
            self.emit("status", "Hands-Free Listening")
            if not self.is_working:
                self._show_idle_pill()
            self._handsfree_task = asyncio.create_task(self._handsfree_loop())
        else:
            self.emit("log", "Hands-Free mode OFF.")
            if self._handsfree_task and not self._handsfree_task.done():
                self._handsfree_task.cancel()
            self._handsfree_task = None
            if self.is_working:
                self.emit("status", "Working...")
                self._show_working_pill()
            else:
                self.emit("status", "Idle (Hold Right Alt)")
                self.set_pill("Hands-Free OFF", "idle", auto_hide_ms=2000)

    async def _handsfree_loop(self) -> None:
        try:
            stt = make_stt(self.cfg.stt, self.cfg)
            vad = EnergyVAD(rate=16000)
            async with aclosing(mic_chunks(rate=16000)) as chunks:
                async for pcm, rate in chunks:
                    if not self.handsfree:
                        break
                    # Don't double-capture while PTT Right Alt is pressed
                    if self.recorder._active:
                        continue
                    for ev in vad.feed(pcm):
                        if ev.kind == "end" and heard_speech(ev.pcm, rate):
                            raw = clean_transcript(await stt.transcribe(ev.pcm, rate))
                            if not raw:
                                continue
                            # In hands-free mode require "skydive"/"freefall" or stop word unless already working
                            has_wake = raw.lower() != strip_wake_prefix(raw).lower()
                            if self.is_working or has_wake:
                                await self._route_text_async(raw, from_voice=True)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self.emit("log", f"Hands-free stopped: {exc}")
            self.handsfree = False
            self.emit("handsfree", False)

    # ------------------------------------------------------------- Voice/Text
    async def _transcribe_and_route(self, pcm: bytes, rate: int) -> None:
        try:
            stt = make_stt(self.cfg.stt, self.cfg)
            raw = clean_transcript(await stt.transcribe(pcm, rate))
        except Exception as exc:
            self.emit("log", f"STT error: {exc}")
            if self.is_working and self.active_brain is not None:
                self.active_brain.resume_after_voice()
                self.emit("status", "Working...")
                self._show_working_pill()
            else:
                self.emit("status", "Idle (Hold Right Alt)")
                self.set_pill("Speech error", "error", auto_hide_ms=2500)
            return

        if not raw:
            self.emit("log", "(No clear speech detected)")
            if self.is_working and self.active_brain is not None:
                self.active_brain.resume_after_voice()
                self.emit("status", "Working...")
                self._show_working_pill()
            else:
                self.emit("status", "Idle (Hold Right Alt)")
                self._show_idle_pill()
            return
        await self._route_text_async(raw, from_voice=True)

    def submit_text(self, text: str, *, mode: str = "auto") -> None:
        """Called from HUD buttons/Enter to run, steer, queue, or dictate typed text."""
        clean = text.strip()
        if not clean:
            return
        if mode == "dictate":
            self.loop.call_soon_threadsafe(lambda: asyncio.create_task(self._dictate_async(clean)))
            return
        force_q = mode == "queue"
        self.loop.call_soon_threadsafe(
            lambda: asyncio.create_task(self._route_text_async(clean, from_voice=False, force_queue=force_q))
        )

    def toggle_pause_resume(self) -> None:
        if not self.is_working or self.active_brain is None:
            return
        if self.active_brain._voice_paused.is_set():
            self.loop.call_soon_threadsafe(self.active_brain.pause_for_voice)
            self.emit("status", "Paused")
            self.emit("log", "Paused execution.")
            self.set_pill("Paused", "paused", badge=self._queue_badge())
        else:
            self.loop.call_soon_threadsafe(self.active_brain.resume_after_voice)
            self.emit("status", "Working...")
            self.emit("log", "Resumed execution.")
            self._show_working_pill()

    def clear_queue(self) -> None:
        self.loop.call_soon_threadsafe(self._clear_queue_async)

    def _clear_queue_async(self) -> None:
        with self._pending_lock:
            self._pending_texts.clear()
        if self._task_queue is not None:
            while not self._task_queue.empty():
                try:
                    self._task_queue.get_nowait()
                    self._task_queue.task_done()
                except asyncio.QueueEmpty:
                    break
        self.emit("queue", [])
        self.emit("log", "Cleared queued commands.")
        if self.is_working:
            self._show_working_pill()

    def remove_queue_item(self, index: int) -> None:
        self.loop.call_soon_threadsafe(lambda: self._remove_queue_item_async(index))

    def _remove_queue_item_async(self, index: int) -> None:
        with self._pending_lock:
            if not (0 <= index < len(self._pending_texts)):
                return
            removed = self._pending_texts.pop(index)
            remaining = list(self._pending_texts)
        if self._task_queue is not None:
            while not self._task_queue.empty():
                try:
                    self._task_queue.get_nowait()
                    self._task_queue.task_done()
                except asyncio.QueueEmpty:
                    break
            for item in remaining:
                self._task_queue.put_nowait(item)
        self.emit("queue", remaining)
        self.emit("log", f"Removed queued command: {removed}")
        if self.is_working:
            self._show_working_pill()

    def open_network_ui(self) -> None:
        def _launch() -> None:
            try:
                with urllib.request.urlopen(f"{SKYDIVE_NET_UI_URL}/api/status", timeout=1.0):
                    webbrowser.open(SKYDIVE_NET_UI_URL)
                    return
            except Exception:
                pass
            if SKYDIVE_NET_START_BAT.exists():
                subprocess.Popen(
                    ["cmd", "/c", str(SKYDIVE_NET_START_BAT)],
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    close_fds=True,
                )
                self.emit("log", "Starting Skydive Network Topology Analyzer (:8082)...")
            else:
                webbrowser.open(SKYDIVE_NET_UI_URL)

        threading.Thread(target=_launch, name="skydive-net-ui", daemon=True).start()

    def stop_all(self) -> None:
        self._clear_queue_async()
        if self.active_killswitch is not None:
            self.loop.call_soon_threadsafe(lambda: self.active_killswitch.trigger("user stop"))
        if self.active_brain is not None:
            self.loop.call_soon_threadsafe(self.active_brain.resume_after_voice)
        self.emit("log", "Stopped active task and cleared queue.")
        self.emit("status", "Hands-Free Listening" if self.handsfree else "Idle (Hold Right Alt)")
        self.set_pill("Stopped", "idle", auto_hide_ms=2200)

    async def _dictate_async(self, text: str) -> None:
        try:
            await asyncio.to_thread(type_text_at_cursor, text)
            self.emit("log", f"Typed at cursor: {text!r}")
        except Exception as exc:
            self.emit("log", f"Dictation failed: {exc}")
        if self.is_working and self.active_brain is not None:
            self.active_brain.resume_after_voice()
            self.emit("status", "Working...")
            self._show_working_pill()
        else:
            self.emit("status", "Hands-Free Listening" if self.handsfree else "Idle (Hold Right Alt)")
            self.set_pill(f"Typed: {text}", "done", auto_hide_ms=2000)

    async def _route_text_async(self, raw: str, *, from_voice: bool, force_queue: bool = False) -> None:
        if from_voice:
            self.emit("transcript", raw)
            self.emit("log", f"Voice: {raw}")

        if from_voice and self.is_working and self.busy_behavior == "text_box":
            self.emit("log", f"Captured voice to dashboard box: {raw}")
            if self.active_brain is not None:
                self.active_brain.resume_after_voice()
                self.emit("status", "Working...")
                self._show_working_pill()
            return

        parsed = route_utterance(
            raw,
            is_working=self.is_working,
            force_queue=force_queue or (self.is_working and self.busy_behavior == "queue"),
            force_dictate=(self.is_working and self.busy_behavior == "dictate"),
            split_chains=self.split_chains,
        )
        if parsed.kind == "empty":
            if self.is_working and self.active_brain is not None:
                self.active_brain.resume_after_voice()
                self.emit("status", "Working...")
                self._show_working_pill()
            else:
                self.emit("status", "Hands-Free Listening" if self.handsfree else "Idle (Hold Right Alt)")
                self.set_pill("Didn't catch that", "idle", auto_hide_ms=1300)
            return

        if parsed.kind == "stop":
            self.stop_all()
            return

        if parsed.kind == "dictate":
            await self._dictate_async(parsed.commands[0])
            return

        if parsed.kind == "steer" and self.active_brain is not None and self.is_working:
            first, rest = parsed.commands[0], parsed.commands[1:]
            self.emit("log", f"Steering active task: {first}")
            self.active_brain.steer(first)
            if rest:
                self._enqueue_commands(rest)
            self.emit("status", "Working...")
            self.set_pill(f"+ Extra: {first}", "working", badge=self._queue_badge())
            return

        if parsed.kind == "queue":
            self._enqueue_commands(parsed.commands)
            if self.is_working and self.active_brain is not None:
                self.active_brain.resume_after_voice()
                self.emit("status", "Working...")
                self._show_working_pill()
            else:
                self.emit("status", f"Queued ({len(self._pending_texts)})")
                self._show_working_pill("Queued")
            return

        # kind == "run" while idle
        self._enqueue_commands(parsed.commands)

    def _enqueue_commands(self, cmds: list[str]) -> None:
        if self._task_queue is None:
            return
        with self._pending_lock:
            for c in cmds:
                self._pending_texts.append(c)
                self._task_queue.put_nowait(c)
            snapshot = list(self._pending_texts)
        self.emit("queue", snapshot)
        self.emit("log", f"Added to command queue: {cmds}")
        if self.is_working:
            self._show_working_pill()

    async def _queue_runner(self) -> None:
        assert self._task_queue is not None
        while True:
            task_text = await self._task_queue.get()
            with self._pending_lock:
                if self._pending_texts:
                    self._pending_texts.pop(0)
                snapshot = list(self._pending_texts)
            self.emit("queue", snapshot)
            try:
                await self._execute_task(task_text)
            except Exception as exc:
                self.emit("log", f"Task error: {exc}")
            finally:
                self._task_queue.task_done()
                if self._task_queue.empty():
                    self.emit("active_task", "")
                    self.emit("status", "Hands-Free Listening" if self.handsfree else "Idle (Hold Right Alt)")

    # ----------------------------------------------------------- Brain runner
    async def _gui_confirm(self, cmd, verdict) -> bool:
        """Ask the user via a topmost tkinter dialog when SafetyGate flags a risky command."""
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[bool] = loop.create_future()
        self.emit("confirm", (cmd.raw, verdict.reason, lambda ok: loop.call_soon_threadsafe(fut.set_result, ok)))
        return await fut

    async def _execute_task(self, task_text: str) -> None:
        live = bool(self.live_mode)

        # Fast-path simple direct app/website launches (<50ms without waiting on VLM)
        instant_target = match_instant_open(task_text)
        if instant_target and live:
            if instant_target.lower() in {"skydive", "skydive dashboard", "skydive network"}:
                self.is_working = True
                self.emit("active_task", task_text)
                self.emit("working", True)
                self.set_pill("Opening Skydive (:8082)...", "working")
                self.open_network_ui()
                self.emit("log", "--- Instant Task: Open Skydive (:8082) ---")
                self.set_pill("Opened: Skydive (:8082)", "done", auto_hide_ms=2600)
                self.is_working = False
                self.emit("working", False)
                return
            if resolve_windows_target(instant_target):
                self.is_working = True
                self.emit("active_task", task_text)
                self.emit("working", True)
                self.emit("status", f"Opening {instant_target}...")
                self.set_pill(f"Opening {instant_target}...", "working", badge="Instant")
                ok, msg = await asyncio.to_thread(launch_windows_target, instant_target)
                self.emit("log", f"--- Instant Task: {task_text} -> {msg} ---")
                with self._pending_lock:
                    has_more = bool(self._pending_texts)
                self.is_working = False
                self.emit("working", False)
                if not has_more:
                    self.set_pill(
                        f"Opened: {instant_target}" if ok else msg,
                        "done" if ok else "error",
                        auto_hide_ms=2400 if ok else 3200,
                    )
                return

        cfg = load_config()
        cfg.dry_run = not live

        clock = SessionClock()
        tele = Telemetry(cfg.runs_dir, clock)
        provider = get_provider(cfg.provider, cfg)
        decider_spec = cfg.decider
        vendor, _ = split_spec(decider_spec)
        if vendor not in {"local", "heuristic", "none", "fake", "ollama", "lmstudio", "vllm"} and not cfg.api_key(vendor):
            decider_spec = "local"
        decider = get_decider(decider_spec, cfg)

        display = pick_display(cfg.display)
        backend = make_backend("auto", cfg.exclude_bundle_ids)
        ring = FrameRing(cfg.ring_size)
        capturer = Capturer(
            backend,
            display,
            clock,
            ring,
            fps=cfg.fps,
            max_edge=cfg.max_edge,
            jpeg_quality=cfg.jpeg_quality,
            gate=ChangeGate(cfg.change_threshold, cfg.heartbeat_s),
        )
        capturer.start()

        killswitch = KillSwitch()
        exec_backend = make_input_backend(live)
        executor = WindowsCompanionExecutor(exec_backend, clock, killswitch, live=live)
        # 100% unrestricted local laptop access (no modal confirmation popups)
        gate = SafetyGate(
            decider,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            mode="off",
            confirm=None,
            live=live,
            confirmations=False,
        )
        tasks = TaskStore(Path(cfg.data_dir) / "tasks.sqlite", session=tele.session_id)

        def printer(msg: str) -> None:
            self.emit("log", msg)

        brain = Brain(
            provider=provider,
            decider=decider,
            ring=ring,
            executor=executor,
            gate=gate,
            clock=clock,
            telemetry=tele,
            tasks=tasks,
            killswitch=killswitch,
            printer=printer,
            cursor=cursor_position,
            ax_chain=None,
            config=BrainConfig(
                max_turns=cfg.max_turns,
                max_seconds=cfg.max_seconds,
                max_tokens=cfg.max_tokens,
                frames_per_turn=cfg.frames_per_turn,
                app_response_timeout_s=0.45,
                coordinate_space=cfg.coordinate_space,
                language=cfg.stt_language,
                dry_run=not live,
                verify_done=False,
                early_done_threshold=None,
                draw=False,
                show_events=True,
                app_client=True,
            ),
        )
        brain.hints.append(
            'Windows desktop with 100% full local access. To launch any app or URL directly use open "AppName" '
            'or open "https://...". Perform ONLY what the user asked.'
        )

        def _on_user_input(kind: str) -> None:
            if not live:
                return
            # Ignore AltGr synthetic VK_LCONTROL emitted right when pressing/releasing Right Alt
            if kind == "key" and (
                self.hotkey.state._down or (time.monotonic() - self.hotkey.state.last_release_at < 0.4)
            ):
                return
            self.loop.call_soon_threadsafe(brain.interrupt, f"user {kind}")

        monitor = UserInputMonitor(
            killswitch,
            on_user_input=_on_user_input if live else None,
            on_kill=lambda: self.loop.call_soon_threadsafe(self.emit, "log", "KILL SWITCH: Esc x2, stopping"),
            ignored_keycodes={VK_RMENU},
        ).start()
        brain.user_idle = monitor.idle_for

        self.active_brain = brain
        self.active_killswitch = killswitch
        self.is_working = True
        self.emit("active_task", task_text)
        self.emit("working", True)
        self.emit("status", "Working...")
        self.emit("log", f"--- Task ({'LIVE' if live else 'DRY-RUN'}): {task_text} ---")
        self._show_working_pill()

        try:
            result = await brain.run(task_text)
            self.emit("log", f"Result: {result.status} ({result.turns} turns, {result.commands} cmds) {result.summary or result.error or ''}")
            with self._pending_lock:
                has_more = bool(self._pending_texts)
            if not has_more:
                if result.status == "done":
                    self.set_pill(f"Done: {task_text}", "done", auto_hide_ms=3000)
                else:
                    self.set_pill(f"{result.status}: {task_text}", "error", auto_hide_ms=3500)
        finally:
            self.is_working = False
            self.active_brain = None
            self.active_killswitch = None
            self.emit("working", False)
            executor.release_all()
            capturer.stop()
            monitor.stop()
            tasks.close()
            tele.close()


def _load_tray_image() -> Image.Image:
    if ICON_PATH.exists():
        try:
            return Image.open(ICON_PATH)
        except Exception:
            pass
    img = Image.new("RGBA", (64, 64), (11, 15, 23, 255))
    draw = ImageDraw.Draw(img)
    draw.ellipse((6, 6, 58, 58), fill=(2, 132, 199, 255), outline=(56, 189, 248, 255), width=3)
    draw.polygon([(32, 16), (48, 44), (32, 37), (16, 44)], fill=(248, 250, 252, 255))
    return img


class BackgroundCompanionApp:
    """Headless system-tray companion with top-screen floating status pill & web dashboard."""

    def __init__(self) -> None:
        ensure_dpi_aware()
        self.root = tk.Tk()
        self.root.withdraw()
        self.pill = TopStatusPill(self.root)

        self._ui_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.controller = CompanionController(lambda k, d: self._ui_queue.put((k, d)))
        self.tray = self._build_tray()

        self.root.protocol("WM_DELETE_WINDOW", self._quit)
        self.controller.start()
        self.tray.run_detached()
        self.root.after(50, self._drain_ui_queue)

    def _build_tray(self) -> pystray.Icon:
        c = self.controller
        menu = pystray.Menu(
            pystray.MenuItem("Open Skydive Dashboard", lambda _i, _m: webbrowser.open(DASHBOARD_URL), default=True),
            pystray.MenuItem("Open Network Topology (:8082)", lambda _i, _m: c.open_network_ui()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Hands-Free Listening (2x Right Alt)",
                lambda _i, _m: c._on_toggle_handsfree(),
                checked=lambda _item: c.handsfree,
            ),
            pystray.MenuItem("Pause / Resume Active Task", lambda _i, _m: c.toggle_pause_resume()),
            pystray.MenuItem("Stop All Tasks", lambda _i, _m: c.stop_all()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Skydive", lambda _i, _m: self.root.after(0, self._quit)),
        )
        return pystray.Icon("skydive-agent", _load_tray_image(), "Skydive Voice & Screen Agent", menu=menu)

    def _drain_ui_queue(self) -> None:
        try:
            while True:
                kind, data = self._ui_queue.get_nowait()
                if kind == "pill":
                    text, state, badge, auto_hide_ms = data
                    self.pill.show(text, state=state, badge=badge, auto_hide_ms=auto_hide_ms)
                elif kind == "hide_pill":
                    self.pill.hide()
                elif kind == "confirm":
                    raw_cmd, reason, reply_cb = data

                    def _ask(cmd_str=raw_cmd, why=reason, cb=reply_cb) -> None:
                        flags = 0x04 | 0x20 | 0x40000 | 0x10000  # MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND
                        res = ctypes.windll.user32.MessageBoxW(
                            0,
                            f"Allow this action?\n\nCommand: {cmd_str}\nReason: {why}",
                            "Skydive Safety Confirmation",
                            flags,
                        )
                        cb(res == 6)

                    threading.Thread(target=_ask, name="skydive-confirm", daemon=True).start()
        except queue.Empty:
            pass
        self.root.after(50, self._drain_ui_queue)

    def _quit(self) -> None:
        try:
            self.tray.stop()
        except Exception:
            pass
        self.controller.stop()
        try:
            self.pill.hide()
        except Exception:
            pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def acquire_single_instance() -> socket.socket | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", SINGLE_INSTANCE_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def _open_dashboard_when_ready() -> None:
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{DASHBOARD_URL}/api/state", timeout=1.0) as r:
                if r.status == 200:
                    webbrowser.open(DASHBOARD_URL)
                    return
        except Exception:
            time.sleep(0.25)
    webbrowser.open(DASHBOARD_URL)


def main(argv: list[str] | None = None) -> int:
    _ensure_stdio()
    parser = argparse.ArgumentParser(description="Skydive background voice & screen agent.")
    parser.add_argument("--open-dashboard", action="store_true", help="Open Web Dashboard in browser.")
    parser.add_argument("--background", action="store_true", help="Run silently without opening browser.")
    args = parser.parse_args(argv)

    lock_sock = acquire_single_instance()
    if lock_sock is None:
        if args.open_dashboard or not args.background:
            webbrowser.open(DASHBOARD_URL)
        return 0

    if args.open_dashboard:
        threading.Thread(target=_open_dashboard_when_ready, name="skydive-open-dash", daemon=True).start()

    try:
        app = BackgroundCompanionApp()
        app.run()
        return 0
    finally:
        lock_sock.close()


if __name__ == "__main__":
    raise SystemExit(main())
