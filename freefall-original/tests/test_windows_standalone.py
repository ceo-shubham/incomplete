"""Tests for standalone Windows open, instant command dispatch, and freefall_stt."""

from __future__ import annotations

import asyncio
import io
from pathlib import Path
import sys
import wave

import httpx

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from freefall import instant
from freefall.act.executor import Executor
from freefall.act.windows import resolve_windows_target
from freefall.clock import SessionClock
from freefall.commands import Command
from freefall.safety import KillSwitch


def test_windows_open_resolution_and_dry_run():
    assert resolve_windows_target("Google Chrome")
    assert resolve_windows_target("Notepad")
    assert resolve_windows_target("YouTube") == "https://www.youtube.com"
    assert resolve_windows_target("example.com") == "https://example.com"

    class _Noop:
        name = "noop"

        def post(self, _ev):
            return None

    exe = Executor(_Noop(), SessionClock(), KillSwitch(), live=False)
    res = asyncio.run(exe.execute(Command("open", {"text": "Google Chrome"}, 'open "Google Chrome"'), None))
    assert res.error is None
    assert res.injected is False


def test_instant_match_for_open_google_chrome():
    intent = instant.match("Open Google Chrome.", platform="windows")
    assert intent is not None
    assert intent.kind == "open"
    assert intent.text == "Google Chrome"
    assert instant.plan(intent, 640, 360) == ['open "Google Chrome"']


def test_cli_loop_flag_and_voice_exit_phrases():
    from freefall.cli import _is_voice_exit, build_parser

    args = build_parser().parse_args(["run", "--voice", "--loop"])
    assert args.voice is True
    assert args.loop is True
    assert _is_voice_exit("Quit Freefall.") is True
    assert _is_voice_exit("stop listening") is True
    assert _is_voice_exit("open chrome") is False


def test_standalone_freefall_stt_health_and_transcribe():
    import freefall_stt

    freefall_stt.get_model()

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=freefall_stt.app), base_url="http://127.0.0.1:8178"
        ) as client:
            h = await client.get("/health")
            assert h.status_code == 200
            assert h.json()["status"] == "ok"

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

    asyncio.run(check())


def test_brain_stops_repeated_app_launches_even_when_frames_change():
    from freefall.act.executor import Executor
    from freefall.brain import Brain, BrainConfig
    from freefall.capture.ring import FrameRing
    from freefall.providers.fake import FakeProvider
    from freefall.safety import SafetyGate
    from freefall.types import Frame

    class _Noop:
        name = "noop"

        def post(self, _ev):
            return None

    async def go():
        ring = FrameRing(4)
        ring.push(Frame(b"\xff\xd8\xff\xd9", 640, 360, 0.0, changed=True), seq=1)
        clock = SessionClock()
        ks = KillSwitch()
        exe = Executor(_Noop(), clock, ks, live=False)
        gate = SafetyGate(None, mode="off", live=False)
        loop_reply = 'press win\ntype "Google Chrome"\npress enter\n'
        provider = FakeProvider(script=[loop_reply] * 6)
        brain = Brain(
            provider=provider,
            decider=None,
            ring=ring,
            executor=exe,
            gate=gate,
            clock=clock,
            killswitch=ks,
            printer=lambda _m: None,
            config=BrainConfig(max_turns=6, dry_run=True, verify_done=False),
        )
        res = await brain.run("Open YouTube")
        assert res.status == "stuck"
        assert res.turns == 3

    asyncio.run(go())


def test_transcribe_via_hex_json_parsing_and_real_silence(tmp_path, monkeypatch):
    import json
    import subprocess
    import freefall_stt

    wav_path = tmp_path / "sil.wav"
    with wave.open(str(wav_path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 8000)

    def _fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(
            args=["hex.com"],
            returncode=0,
            stdout=json.dumps({"status": "transcript", "text": "Open YouTube and search Python tutorials"}),
            stderr="",
        )

    monkeypatch.setattr(freefall_stt, "HEX_BIN", Path("hex.com"))
    monkeypatch.setattr(freefall_stt.subprocess, "run", _fake_run)
    assert freefall_stt.transcribe_via_hex(str(wav_path), "en") == (
        True,
        "Open YouTube and search Python tutorials",
    )

    monkeypatch.setattr(freefall_stt, "HEX_BIN", None)
    monkeypatch.setattr(freefall_stt, "find_hex_cli", lambda: None)
    assert freefall_stt.transcribe_via_hex(str(wav_path), "en") == (False, "")

    real_hex = freefall_stt.find_hex_cli()
    if real_hex is not None:
        monkeypatch.setattr(freefall_stt, "HEX_BIN", real_hex)
        assert freefall_stt.transcribe_via_hex(str(wav_path), "en") == (True, "")
        assert freefall_stt.health()["model"] == "hex:parakeet_unified_en"


def test_task_store_close_open_clears_stale_tasks(tmp_path):
    from freefall.tasks import TaskStore

    db_path = tmp_path / "tasks.sqlite"
    s1 = TaskStore(db_path, session="s1")
    s1.add("Open Google Chrome.", activate=True)
    assert s1.active() is not None
    s1.close()

    s2 = TaskStore(db_path, session="s2")
    closed = s2.close_open()
    assert closed == 1
    assert s2.active() is None
    assert s2.summary() == "none"
    s2.close()


def test_brain_skips_duplicate_open_on_subsequent_turn():
    from freefall.act.executor import Executor
    from freefall.brain import Brain, BrainConfig
    from freefall.capture.ring import FrameRing
    from freefall.providers.fake import FakeProvider
    from freefall.safety import SafetyGate
    from freefall.types import Frame

    class _CountingBackend:
        name = "counting"

        def __init__(self):
            self.events = []

        def post(self, ev):
            self.events.append(ev)

    async def go():
        ring = FrameRing(4)
        ring.push(Frame(b"\xff\xd8\xff\xd9", 640, 360, 0.0, changed=True), seq=1)
        clock = SessionClock()
        ks = KillSwitch()
        backend = _CountingBackend()
        exe = Executor(backend, clock, ks, live=False)
        gate = SafetyGate(None, mode="off", live=False)
        provider = FakeProvider(
            script=[
                'open "https://www.youtube.com"\n',
                'open "https://www.youtube.com"\ntype "Python tutorials"\ndone "ok"\n',
            ]
        )
        brain = Brain(
            provider=provider,
            decider=None,
            ring=ring,
            executor=exe,
            gate=gate,
            clock=clock,
            killswitch=ks,
            printer=lambda _m: None,
            config=BrainConfig(max_turns=4, dry_run=True, verify_done=False),
        )
        res = await brain.run("Open YouTube and search Python tutorials")
        assert res.status == "done"
        assert res.turns == 2
        assert any("skipped:" in c and "https://www.youtube.com" in c for c in brain.confirmed)

    asyncio.run(go())


def test_rshift_ralt_hotkey_parsing_and_monitor():
    import pytest
    from freefall.act.interrupt import UserInputMonitor, format_ptt_hotkey, parse_ptt_hotkey
    from freefall.act.interrupt_win import KBDLLHOOKSTRUCT, VK_RMENU, VK_RSHIFT, WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP, key_state_event
    from freefall.safety.killswitch import KillSwitch

    assert parse_ptt_hotkey("rshift+ralt") == frozenset({VK_RSHIFT, VK_RMENU})
    assert format_ptt_hotkey("rshift+ralt") == "Right Shift + Right Alt"
    assert parse_ptt_hotkey("off") == frozenset()
    with pytest.raises(ValueError):
        parse_ptt_hotkey("rshift+invalidkey")

    assert key_state_event(WM_KEYDOWN, KBDLLHOOKSTRUCT(VK_RSHIFT, 1, 0, 0, 0)) == (True, VK_RSHIFT, False)
    assert key_state_event(WM_SYSKEYDOWN, KBDLLHOOKSTRUCT(VK_RMENU, 1, 0, 0, 0)) == (True, VK_RMENU, False)
    assert key_state_event(WM_KEYUP, KBDLLHOOKSTRUCT(VK_RSHIFT, 1, 0, 0, 0)) == (False, VK_RSHIFT, False)
    assert key_state_event(WM_SYSKEYUP, KBDLLHOOKSTRUCT(VK_RMENU, 1, 0, 0, 0)) == (False, VK_RMENU, False)

    downs, ups, user_inputs = [], [], []
    mon = UserInputMonitor(
        KillSwitch(),
        on_user_input=user_inputs.append,
        hotkey_codes=parse_ptt_hotkey("rshift+ralt"),
        on_hotkey_down=lambda: downs.append(1),
        on_hotkey_up=lambda: ups.append(1),
    )

    # Left Shift + Left Alt must NOT trigger Right Shift + Right Alt.
    mon.handle_key_state(True, 0xA0, tagged=False)
    mon.handle_key_state(True, 0xA4, tagged=False)
    assert downs == []
    mon.handle_key_state(False, 0xA0, tagged=False)
    mon.handle_key_state(False, 0xA4, tagged=False)

    # Right Shift + Right Alt together fires down once even across key repeats, and up once on release.
    mon.handle_key_state(True, VK_RSHIFT, tagged=False)
    mon.handle("key_down", VK_RSHIFT, tagged=False)
    assert downs == []
    mon.handle_key_state(True, VK_RMENU, tagged=False)
    mon.handle("key_down", VK_RMENU, tagged=False)
    mon.handle_key_state(True, VK_RMENU, tagged=False)  # OS auto-repeat
    assert downs == [1]
    assert ups == []
    assert user_inputs == []  # Hotkey presses are routed cleanly without spamming user_input.

    mon.handle_key_state(False, VK_RSHIFT, tagged=False)
    assert ups == [1]
    assert mon.hotkey_active is False

    # Tagged events from Freefall itself must never trigger the hotkey.
    mon.handle_key_state(True, VK_RSHIFT, tagged=True)
    mon.handle_key_state(True, VK_RMENU, tagged=True)
    assert downs == [1]


def test_hotkey_capture_hold_silence_and_quick_tap():
    import array
    import math
    from freefall.audio import FakeSTT, capture_hotkey_utterance

    rate = 16000
    step_samples = rate * 30 // 1000
    speech_chunk = array.array(
        "h", (int(8000 * math.sin(2 * math.pi * 220 * i / rate)) for i in range(step_samples))
    ).tobytes()
    silence_chunk = b"\x00\x00" * step_samples

    async def go_hold_speech():
        press = asyncio.Event()
        press.set()
        held = [True]
        count = [0]

        async def chunks():
            while count[0] < 30:
                count[0] += 1
                if count[0] >= 25:
                    held[0] = False
                yield speech_chunk, rate
                await asyncio.sleep(0.002)

        stt = FakeSTT("open chrome")
        txt = await capture_hotkey_utterance(
            stt,
            chunks,
            press,
            lambda: held[0],
            lambda _m: None,
            tap_threshold_s=0.01,
            release_tail_s=0.01,
        )
        assert txt == "open chrome"
        assert stt.calls == 1

    async def go_silent_hold():
        press = asyncio.Event()
        press.set()
        held = [True]
        count = [0]

        async def chunks():
            while count[0] < 10:
                count[0] += 1
                if count[0] >= 5:
                    held[0] = False
                yield silence_chunk, rate
                await asyncio.sleep(0.002)

        stt = FakeSTT("should not be called")
        txt = await capture_hotkey_utterance(
            stt,
            chunks,
            press,
            lambda: held[0],
            lambda _m: None,
            tap_threshold_s=0.0,
            release_tail_s=0.005,
        )
        assert txt == ""
        assert stt.calls == 0

    async def go_quick_tap_vad():
        press = asyncio.Event()
        press.set()

        async def chunks():
            # 2 silent chunks while tap releases, then 25 speech chunks (~750ms), then 20 silent hangover chunks.
            for _ in range(2):
                yield silence_chunk, rate
            for _ in range(25):
                yield speech_chunk, rate
            for _ in range(20):
                yield silence_chunk, rate

        stt = FakeSTT("open notepad")
        txt = await capture_hotkey_utterance(
            stt,
            chunks,
            press,
            lambda: False,
            lambda _m: None,
            tap_threshold_s=0.5,
            release_tail_s=0.001,
            tap_idle_timeout_s=2.0,
        )
        assert txt == "open notepad"
        assert stt.calls == 1

    asyncio.run(go_hold_speech())
    asyncio.run(go_silent_hold())
    asyncio.run(go_quick_tap_vad())


def test_brain_voice_pause_injects_followup_and_resumes():
    from freefall.act.executor import Executor
    from freefall.brain import Brain, BrainConfig
    from freefall.capture.ring import FrameRing
    from freefall.providers.fake import FakeProvider
    from freefall.safety import SafetyGate
    from freefall.types import Frame

    class _Noop:
        name = "noop"

        def post(self, _ev):
            return None

    async def go():
        ring = FrameRing(4)
        ring.push(Frame(b"\xff\xd8\xff\xd9", 640, 360, 0.0, changed=True), seq=1)
        clock = SessionClock()
        ks = KillSwitch()
        exe = Executor(_Noop(), clock, ks, live=False)
        gate = SafetyGate(None, mode="off", live=False)
        provider = FakeProvider(
            script=[
                'open "Google Chrome"\n',
                'open "Notepad"\ndone "handled follow-up"\n',
            ]
        )
        brain = Brain(
            provider=provider,
            decider=None,
            ring=ring,
            executor=exe,
            gate=gate,
            clock=clock,
            killswitch=ks,
            printer=lambda _m: None,
            config=BrainConfig(max_turns=4, dry_run=True, verify_done=False),
        )

        async def inject_mid_task():
            while len(provider.calls) < 1:
                await asyncio.sleep(0.01)
            brain.begin_voice_pause()
            await asyncio.sleep(0.05)
            brain.end_voice_pause("also open Notepad")

        t = asyncio.create_task(inject_mid_task())
        res = await brain.run("Open Chrome")
        await t
        assert res.status == "done"
        assert res.turns == 2
        assert "also open Notepad" in brain.transcript
        ctx2 = provider.calls[1]["messages"][1].content
        assert "also open Notepad" in ctx2

    asyncio.run(go())


def test_cli_ptt_hotkey_config_and_validation(tmp_path):
    from freefall.cli import _config_from_args, build_parser, cmd_run
    from freefall.config import load_config

    cfg_file = tmp_path / "f.toml"
    cfg_file.write_text('ptt_hotkey = "rshift+ralt"\n', encoding="utf-8")
    loaded = load_config(cfg_file)
    assert loaded.ptt_hotkey == "rshift+ralt"

    parser = build_parser()
    args = parser.parse_args(["run", "--config", str(cfg_file), "--voice", "--ptt-hotkey", "off"])
    assert _config_from_args(args).ptt_hotkey == "off"

    bad = parser.parse_args(["run", "--config", str(cfg_file), "--voice", "--ptt-hotkey", "badkey"])
    assert cmd_run(bad) == 2

    no_tap = parser.parse_args(["run", "--config", str(cfg_file), "--voice", "--ptt-hotkey", "rshift+ralt", "--no-tap"])
    assert cmd_run(no_tap) == 2
