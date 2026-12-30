"""Tests for Skydive Windows Voice & Screen Agent Companion."""

from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path
import wave

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from command_router import is_stop_utterance, match_instant_open, route_utterance, strip_wake_prefix
from dashboard_server import create_dashboard_app
from hotkey_win import RightAltHotkeyListener, RightAltStateMachine
import stt_server
from top_pill import TopStatusPill
from win_executor import WindowsCompanionExecutor, resolve_windows_target


def test_right_alt_state_machine_hold_and_double_tap():
    events: list[str] = []
    sm = RightAltStateMachine(
        hold_threshold_s=0.22,
        double_tap_window_s=0.42,
        on_ptt_start=lambda: events.append("start"),
        on_ptt_stop=lambda: events.append("stop"),
        on_ptt_cancel=lambda: events.append("cancel"),
        on_toggle_handsfree=lambda: events.append("handsfree"),
    )

    # Hold >= 0.22s -> push to talk
    sm.handle_key(True, now=1.0)
    sm.handle_key(True, now=1.1)  # key repeat ignored
    sm.handle_key(False, now=1.5)
    assert events == ["start", "stop"]

    # Double-tap < 0.42s -> cancels brief 2nd-tap PTT capture and toggles hands-free
    events.clear()
    sm.handle_key(True, now=3.0)
    sm.handle_key(False, now=3.05)
    sm.handle_key(True, now=3.20)
    sm.handle_key(False, now=3.25)
    assert "cancel" in events
    assert "handsfree" in events


def test_right_alt_hook_install_and_stop():
    hook = RightAltHotkeyListener(RightAltStateMachine()).start()
    try:
        assert hook.error is None
    finally:
        hook.stop()


def test_command_router_wake_stop_dictate_queue_steer():
    assert strip_wake_prefix("Skydive, open Notepad") == "open Notepad"
    assert strip_wake_prefix("Hey Skydive open Chrome") == "open Chrome"
    assert is_stop_utterance("Skydive ruk jao")
    assert is_stop_utterance("cancel")
    assert not is_stop_utterance("open skydive dashboard")

    r_idle = route_utterance("Skydive open Notepad then type hello world", is_working=False, split_chains=True)
    assert r_idle.kind == "run"
    assert r_idle.commands == ["open Notepad", "type hello world"]

    r_steer = route_utterance("actually open Chrome instead", is_working=True)
    assert r_steer.kind == "steer"
    assert r_steer.commands == ["actually open Chrome instead"]

    r_queue = route_utterance("queue open Calculator then close it", is_working=True, split_chains=True)
    assert r_queue.kind == "queue"
    assert r_queue.commands == ["open Calculator", "close it"]

    r_dict = route_utterance("likho hello brother", is_working=True)
    assert r_dict.kind == "dictate"
    assert r_dict.commands == ["hello brother"]

    assert match_instant_open("Skydive open Chrome.") == "Chrome"
    assert match_instant_open("open youtube.com") == "https://youtube.com"
    assert match_instant_open("Notepad kholo") == "Notepad"
    assert match_instant_open("open Chrome and search weather") is None
    assert route_utterance("В", is_working=False).kind == "empty"


def test_resolve_windows_targets_and_dry_run_open():
    assert resolve_windows_target("notepad")
    assert resolve_windows_target("skydive") == "http://localhost:8082"

    from freefall.clock import SessionClock
    from freefall.commands import Command
    from freefall.safety import KillSwitch

    class _Noop:
        name = "noop"

        def post(self, _e):
            return None

    exe = WindowsCompanionExecutor(_Noop(), SessionClock(), KillSwitch(), live=False)
    res = asyncio.run(exe.execute(Command("open", {"text": "Notepad"}, 'open "Notepad"'), None))
    assert res.error is None
    assert res.injected is False


def test_stt_server_endpoints():
    stt_server.get_model()

    async def run_checks():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=stt_server.app), base_url="http://127.0.0.1:8178"
        ) as client:
            h = await client.get("/health")
            assert h.status_code == 200
            assert h.json()["status"] == "ok"

            m = await client.get("/v1/models")
            assert m.status_code == 200
            assert m.json()["data"][0]["id"] == "whisper-1"

            # Upload 0.5s silent 16kHz mono PCM WAV and ensure clean transcription response
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(b"\x00\x00" * 8000)
            resp = await client.post(
                "/v1/audio/transcriptions",
                data={"model": "whisper-1"},
                files={"file": ("test.wav", buf.getvalue(), "audio/wav")},
            )
            assert resp.status_code == 200
            assert "text" in resp.json()

    asyncio.run(run_checks())


def test_dashboard_server_endpoints():
    class _FakeController:
        def __init__(self) -> None:
            self.live_mode = True
            self.split_chains = True
            self.busy_behavior = "steer"
            self.handsfree = False
            self.queue: list[str] = ["open chrome"]
            self.actions: list[str] = []
            self.submitted: list[tuple[str, str]] = []

        def snapshot(self):
            return {
                "status": "Idle (Hold Right Alt)",
                "pill_state": "idle",
                "is_working": False,
                "handsfree": self.handsfree,
                "live_mode": self.live_mode,
                "split_chains": self.split_chains,
                "busy_behavior": self.busy_behavior,
                "queue": list(self.queue),
                "logs": ["[12:00:00] Ready"],
                "active_task": "",
                "last_transcript": "",
                "autostart_enabled": True,
                "provider": "ollama:skydive-vision",
                "stt": "whisper-local:base",
            }

        def submit_text(self, text: str, *, mode: str = "auto") -> None:
            self.submitted.append((text, mode))

        def toggle_pause_resume(self) -> None:
            self.actions.append("pause_resume")

        def stop_all(self) -> None:
            self.actions.append("stop_all")
            self.queue.clear()

        def _on_toggle_handsfree(self) -> None:
            self.handsfree = not self.handsfree
            self.actions.append("toggle_handsfree")

        def clear_queue(self) -> None:
            self.queue.clear()
            self.actions.append("clear_queue")

        def remove_queue_item(self, index: int) -> None:
            self.queue.pop(index)
            self.actions.append(f"remove_{index}")

        def open_network_ui(self) -> None:
            self.actions.append("open_net_ui")

    ctrl = _FakeController()
    app = create_dashboard_app(ctrl)

    async def run_dash():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8787"
        ) as client:
            home = await client.get("/")
            assert home.status_code == 200
            assert "Skydive AI Dashboard" in home.text

            st = await client.get("/api/state")
            assert st.status_code == 200
            assert st.json()["provider"] == "ollama:skydive-vision"
            assert st.json()["autostart_enabled"] is True

            cmd = await client.post("/api/command", json={"text": "open notepad", "mode": "queue"})
            assert cmd.status_code == 200
            assert ctrl.submitted == [("open notepad", "queue")]

            await client.post("/api/settings", json={"live_mode": False, "split_chains": False, "busy_behavior": "queue"})
            assert ctrl.live_mode is False
            assert ctrl.split_chains is False
            assert ctrl.busy_behavior == "queue"

            await client.post("/api/control", json={"action": "remove_queue", "index": 0})
            await client.post("/api/control", json={"action": "toggle_handsfree"})
            await client.post("/api/control", json={"action": "open_net_ui"})
            assert ctrl.queue == []
            assert "toggle_handsfree" in ctrl.actions
            assert "open_net_ui" in ctrl.actions

    asyncio.run(run_dash())


def test_top_status_pill_show_and_hide():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    try:
        pill = TopStatusPill(root)
        long_text = "x" * 100
        pill.show(long_text, state="working", badge="+2 queued", auto_hide_ms=100)
        root.update()
        assert len(pill.var_text.get()) == 72
        assert pill.var_text.get().endswith("...")
        assert pill.var_badge.get() == "+2 queued"
        pill.hide()
        root.update()
        assert pill.win.state() == "withdrawn"
    finally:
        root.destroy()
