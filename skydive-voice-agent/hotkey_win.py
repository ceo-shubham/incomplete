"""Dedicated Windows Right-Alt (VK_RMENU) global hotkey monitor.

Leaves Left Alt (VK_LMENU = 0xA4, used by Hex) completely untouched.
Supports:
  - Hold Right Alt -> push-to-talk (start on press, stop on release)
  - Double-tap Right Alt -> toggle hands-free continuous listening
"""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from ctypes import wintypes
from typing import Callable

from freefall._win32 import OUR_TAG

VK_RMENU = 0xA5
VK_LMENU = 0xA4

WH_KEYBOARD_LL = 13
WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


class RightAltStateMachine:
    """Pure timing state machine for hold-to-talk vs double-tap toggle on Right Alt."""

    def __init__(
        self,
        *,
        hold_threshold_s: float = 0.22,
        double_tap_window_s: float = 0.42,
        toggle_cooldown_s: float = 0.8,
        on_ptt_start: Callable[[], None] | None = None,
        on_ptt_stop: Callable[[], None] | None = None,
        on_ptt_cancel: Callable[[], None] | None = None,
        on_toggle_handsfree: Callable[[], None] | None = None,
    ) -> None:
        self.hold_threshold_s = hold_threshold_s
        self.double_tap_window_s = double_tap_window_s
        self.toggle_cooldown_s = toggle_cooldown_s
        self.on_ptt_start = on_ptt_start
        self.on_ptt_stop = on_ptt_stop
        self.on_ptt_cancel = on_ptt_cancel
        self.on_toggle_handsfree = on_toggle_handsfree

        self._down = False
        self._down_at = 0.0
        self._last_tap_at = -10.0
        self._last_toggle_at = -10.0
        self.last_release_at = -10.0
        self._ptt_active = False

    def handle_key(self, is_down: bool, now: float | None = None) -> list[str]:
        """Process a Right-Alt transition and return fired event names (for testing/telemetry)."""
        now = time.monotonic() if now is None else now
        fired: list[str] = []
        if is_down:
            if self._down:
                return fired  # Ignore OS key-repeat while held
            self._down = True
            self._down_at = now
            self._ptt_active = True
            fired.append("ptt_start")
            if self.on_ptt_start:
                self.on_ptt_start()
            return fired

        if not self._down:
            return fired
        self._down = False
        self.last_release_at = now
        held_for = now - self._down_at
        was_ptt = self._ptt_active
        self._ptt_active = False

        if held_for < self.hold_threshold_s:
            # Quick tap: cancel brief PTT capture or treat second tap as hands-free toggle.
            if now - self._last_tap_at <= self.double_tap_window_s:
                self._last_tap_at = -10.0
                if was_ptt:
                    fired.append("ptt_cancel")
                    if self.on_ptt_cancel:
                        self.on_ptt_cancel()
                if now - self._last_toggle_at >= self.toggle_cooldown_s:
                    self._last_toggle_at = now
                    fired.append("toggle_handsfree")
                    if self.on_toggle_handsfree:
                        self.on_toggle_handsfree()
                return fired
            self._last_tap_at = now
            if was_ptt:
                fired.append("ptt_stop")
                if self.on_ptt_stop:
                    self.on_ptt_stop()
            return fired

        self._last_tap_at = -10.0
        if was_ptt:
            fired.append("ptt_stop")
            if self.on_ptt_stop:
                self.on_ptt_stop()
        return fired


class RightAltHotkeyListener:
    """Installs a low-level Windows keyboard hook dedicated to VK_RMENU (0xA5)."""

    def __init__(self, state_machine: RightAltStateMachine, *, consume_right_alt: bool = True) -> None:
        self.state = state_machine
        self.consume_right_alt = consume_right_alt
        self.error: str | None = None
        self._thread: threading.Thread | None = None
        self._dispatch_thread: threading.Thread | None = None
        self._events: queue.SimpleQueue[tuple[bool, float] | None] = queue.SimpleQueue()
        self._thread_id: int | None = None
        self._ready = threading.Event()

    def _dispatch_loop(self) -> None:
        while True:
            item = self._events.get()
            if item is None:
                break
            is_down, ts = item
            try:
                self.state.handle_key(is_down, now=ts)
            except Exception:
                pass

    def _api(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = LRESULT
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = ctypes.c_int
        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        user32.PeekMessageW.restype = wintypes.BOOL
        user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostThreadMessageW.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HANDLE
        return user32, kernel32

    def _run(self) -> None:
        user32, kernel32 = self._api()
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        def keyboard_proc(n_code, wparam, lparam):
            if n_code >= 0:
                try:
                    info = KBDLLHOOKSTRUCT.from_address(int(lparam))
                    if int(info.dwExtraInfo) != OUR_TAG and int(info.vkCode) == VK_RMENU:
                        wp = int(wparam)
                        if wp in (WM_KEYDOWN, WM_SYSKEYDOWN):
                            self._events.put_nowait((True, time.monotonic()))
                            if self.consume_right_alt:
                                return 1
                        elif wp in (WM_KEYUP, WM_SYSKEYUP):
                            self._events.put_nowait((False, time.monotonic()))
                            if self.consume_right_alt:
                                return 1
                except Exception:
                    pass
            return user32.CallNextHookEx(None, n_code, wparam, lparam)

        hook_ref = HOOKPROC(keyboard_proc)
        hmod = kernel32.GetModuleHandleW(None)
        hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, hook_ref, hmod, 0)
        if not hook:
            self.error = f"could not install Right-Alt hook (Windows error {ctypes.get_last_error()})"
            self._ready.set()
            return
        self._thread_id = int(kernel32.GetCurrentThreadId())
        self._ready.set()
        try:
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
        finally:
            user32.UnhookWindowsHookEx(hook)
            self._thread_id = None

    def start(self) -> "RightAltHotkeyListener":
        self._dispatch_thread = threading.Thread(target=self._dispatch_loop, name="skydive-right-alt-dispatch", daemon=True)
        self._dispatch_thread.start()
        self._thread = threading.Thread(target=self._run, name="skydive-right-alt-hook", daemon=True)
        self._thread.start()
        if not self._ready.wait(2.0):
            self.error = "Right-Alt hook startup timed out"
        return self

    def stop(self) -> None:
        self._events.put_nowait(None)
        if self._thread_id:
            user32, _ = self._api()
            user32.PostThreadMessageW(int(self._thread_id), WM_QUIT, 0, 0)
        if self._thread is not None and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)
        if self._dispatch_thread is not None and self._dispatch_thread.is_alive() and self._dispatch_thread is not threading.current_thread():
            self._dispatch_thread.join(timeout=2.0)
        self._thread_id = None
