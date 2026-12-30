"""Unit tests for UserInputMonitor ignored_keycodes and Brain mid-run voice pause/steering."""

from __future__ import annotations

import asyncio

from freefall.act.executor import Executor
from freefall.act.interrupt import ESC_KEYCODE, UserInputMonitor
from freefall.brain import Brain, BrainConfig
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.providers.fake import FakeProvider
from freefall.safety import KillSwitch, SafetyGate
from freefall.types import Frame


class _NoopBackend:
    name = "noop"

    def post(self, _ev):
        return None


def test_user_input_monitor_ignores_configured_keycodes():
    seen: list[str] = []
    ks = KillSwitch()
    mon = UserInputMonitor(ks, on_user_input=seen.append, ignored_keycodes={0xA5})

    mon.handle("key_down", 0xA5, tagged=False, now=1.0)
    assert seen == []
    assert mon.user_events == 0

    mon.handle("key_down", 0xA4, tagged=False, now=1.1)
    assert seen == ["key_down"]
    assert mon.user_events == 1

    mon.handle("key_down", ESC_KEYCODE, tagged=False, now=1.2)
    mon.handle("key_down", ESC_KEYCODE, tagged=False, now=1.4)
    assert ks.stopped


def test_brain_pause_for_voice_and_steer_updates_task_and_continues():
    async def run_case():
        ring = FrameRing(4)
        ring.push(Frame(b"\xff\xd8\xff\xd9", 640, 480, 0.0, changed=True), seq=1)
        clock = SessionClock()
        ks = KillSwitch()
        exe = Executor(_NoopBackend(), clock, ks, live=False)
        gate = SafetyGate(None, mode="off", live=False)
        provider = FakeProvider(
            [
                'wait 10\ndone "initial"',
                'wait 10\ndone "steered complete"',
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

        # Simulate Right-Alt pause right when turn 1 finishes, then steer after brief delay
        async def trigger_steer():
            await asyncio.sleep(0.05)
            brain.pause_for_voice()
            await asyncio.sleep(0.05)
            brain.steer("also open calculator")

        task = asyncio.create_task(brain.run("open notepad"))
        steerer = asyncio.create_task(trigger_steer())
        # Trigger voice pause synchronously before first turn resolves done or right during turn
        brain.pause_for_voice()
        await steerer
        res = await task
        assert res.status == "done"
        assert "also open calculator" in brain.task
        assert "also open calculator" in brain.transcript

    asyncio.run(run_case())
