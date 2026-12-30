"""Push-to-talk / hotkey-triggered utterance capture (hold-to-talk or quick-tap VAD)."""

from __future__ import annotations

import asyncio
from contextlib import aclosing
import time
from typing import AsyncIterator, Callable

from .stt import STT
from .utterance import clean_transcript, heard_speech
from .vad import EnergyVAD
from .voice import TranscriptionFailed, stt_failure_reason


async def capture_hotkey_utterance(
    stt: STT,
    source_factory: Callable[[], AsyncIterator[tuple[bytes, int]]],
    press_event: asyncio.Event,
    is_held: Callable[[], bool],
    out: Callable[[str], None],
    *,
    label: str = "Right Shift + Right Alt",
    tap_threshold_s: float = 0.35,
    release_tail_s: float = 0.15,
    tap_idle_timeout_s: float = 8.0,
    max_hold_s: float = 30.0,
    prompt_waiting: bool = True,
) -> str:
    """Wait for `press_event`, record audio while held (or via VAD on quick tap), and transcribe.

    Returns empty string if no speech was detected so the caller can return to standby cleanly.
    """
    if prompt_waiting:
        out(f"voice hotkey: hold or tap {label} to speak -> {stt.name}")
    await press_event.wait()
    press_event.clear()

    t_press = time.monotonic()
    out(f"listening ({label})...")
    buf = bytearray()
    rate = 16000
    tail_deadline: float | None = None
    vad: EnergyVAD | None = None
    vad_started_at = time.monotonic()
    tap_mode = False
    pcm_for_stt: bytes | None = None

    source = source_factory()
    async with aclosing(source):
        async for chunk, chunk_rate in source:
            rate = chunk_rate
            now = time.monotonic()
            if tap_mode:
                assert vad is not None
                events = vad.feed(chunk)
                for ev in events:
                    if ev.kind == "end":
                        pcm_for_stt = ev.pcm
                        break
                if pcm_for_stt is not None:
                    break
                if press_event.is_set():
                    press_event.clear()
                    flushed = vad.flush()
                    if flushed:
                        pcm_for_stt = flushed[-1].pcm
                    break
                if not vad._active and now - vad_started_at >= tap_idle_timeout_s:
                    break
                continue

            buf.extend(chunk)
            if now - t_press >= max_hold_s:
                pcm_for_stt = bytes(buf)
                break

            if is_held():
                tail_deadline = None
                continue

            if tail_deadline is None:
                tail_deadline = now + release_tail_s
                continue
            if now < tail_deadline:
                continue

            raw = bytes(buf)
            hold_s = now - t_press - release_tail_s
            if hold_s < tap_threshold_s and not heard_speech(raw, rate):
                tap_mode = True
                vad = EnergyVAD(rate=rate)
                vad_started_at = now
                out("hotkey tap detected: speak your command...")
                step = max(2, rate * 30 // 1000 * 2)
                for off in range(0, len(raw), step):
                    for ev in vad.feed(raw[off : off + step]):
                        if ev.kind == "end":
                            pcm_for_stt = ev.pcm
                            break
                    if pcm_for_stt is not None:
                        break
                if pcm_for_stt is not None:
                    break
                continue

            pcm_for_stt = raw
            break

    if pcm_for_stt is None:
        if tap_mode and vad is not None:
            flushed = vad.flush()
            pcm_for_stt = flushed[-1].pcm if flushed else b""
        else:
            pcm_for_stt = bytes(buf)

    if not pcm_for_stt or not heard_speech(pcm_for_stt, rate):
        out(f"no speech heard; press {label} again.")
        return ""

    try:
        text = clean_transcript(await stt.transcribe(pcm_for_stt, rate))
    except Exception as exc:
        raise TranscriptionFailed(f"{stt.name} ({stt_failure_reason(exc)})") from exc
    return text
