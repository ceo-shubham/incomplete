"""Hex-inspired click-through top-center floating status pill for Skydive Voice Agent."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import tkinter as tk

GWL_EXSTYLE = -20
GA_ROOT = 2

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

LWA_ALPHA = 0x02

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2

DOT_COLORS = {
    "idle": "#94a3b8",
    "recording": "#ef4444",
    "paused": "#f59e0b",
    "transcribing": "#38bdf8",
    "working": "#22c55e",
    "handsfree": "#06b6d4",
    "done": "#22c55e",
    "error": "#ef4444",
}

BADGE_COLORS = {
    "idle": ("#1e293b", "#cbd5e1"),
    "recording": ("#3f151b", "#fca5a5"),
    "paused": ("#3f280d", "#fcd34d"),
    "transcribing": ("#0c2d48", "#7dd3fc"),
    "working": ("#0d3320", "#86efac"),
    "handsfree": ("#083344", "#67e8f9"),
    "done": ("#0d3320", "#86efac"),
    "error": ("#3f151b", "#fca5a5"),
}


def _outer_hwnd(hwnd: int) -> int:
    try:
        user32 = ctypes.windll.user32
        root_hwnd = user32.GetAncestor(hwnd, GA_ROOT)
        return int(root_hwnd or hwnd)
    except Exception:
        return hwnd


def _apply_dwm_rounding(hwnd: int) -> None:
    try:
        pref = ctypes.c_int(DWMWCP_ROUND)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(DWMWA_WINDOW_CORNER_PREFERENCE),
            ctypes.byref(pref),
            ctypes.sizeof(pref),
        )
    except Exception:
        pass


def make_clickthrough(hwnd: int, *, alpha: int = 238) -> None:
    """Make a Windows window non-activating, rounded, hidden from Alt-Tab, and click-through."""
    try:
        user32 = ctypes.windll.user32
        target = _outer_hwnd(hwnd)
        ex_style = user32.GetWindowLongW(target, GWL_EXSTYLE)
        user32.SetWindowLongW(
            target,
            GWL_EXSTYLE,
            ex_style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        )
        user32.SetLayeredWindowAttributes(target, 0, max(120, min(255, alpha)), LWA_ALPHA)
        user32.SetWindowPos(
            target,
            0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        _apply_dwm_rounding(target)
    except Exception:
        pass


class TopStatusPill:
    """Hex-style floating status pill centered near the top of the primary screen.

    Hides automatically when idle so Skydive stays invisible in the background.
    """

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.configure(bg="#2d3a4f")  # crisp 1px outer hairline border

        self.inner = tk.Frame(self.win, bg="#111827", padx=14, pady=8)
        self.inner.pack(padx=1, pady=1)

        # Mini 4-bar waveform / status indicator canvas (Hex-inspired)
        self.wave = tk.Canvas(self.inner, width=22, height=16, bg="#111827", highlightthickness=0)
        self.wave.pack(side="left", padx=(0, 10))
        self._bars = [
            self.wave.create_rectangle(2, 5, 5, 11, fill=DOT_COLORS["idle"], width=0),
            self.wave.create_rectangle(7, 3, 10, 13, fill=DOT_COLORS["idle"], width=0),
            self.wave.create_rectangle(12, 4, 15, 12, fill=DOT_COLORS["idle"], width=0),
            self.wave.create_rectangle(17, 6, 20, 10, fill=DOT_COLORS["idle"], width=0),
        ]

        self.var_text = tk.StringVar(value="Skydive Ready")
        self.lbl = tk.Label(
            self.inner,
            textvariable=self.var_text,
            fg="#f8fafc",
            bg="#111827",
            font=("Segoe UI", 10, "bold"),
            anchor="w",
        )
        self.lbl.pack(side="left")

        self.var_badge = tk.StringVar(value="")
        self.lbl_badge = tk.Label(
            self.inner,
            textvariable=self.var_badge,
            fg="#7dd3fc",
            bg="#1e293b",
            font=("Segoe UI", 8, "bold"),
            padx=7,
            pady=2,
        )
        self.lbl_badge.pack(side="left", padx=(10, 0))

        self._state = "idle"
        self._anim_phase = 0
        self._anim_after_id: str | None = None
        self._hide_after_id: str | None = None
        self._visible = False
        self._style_applied = False

        self.win.update_idletasks()
        self.hide()

    def _draw_wave(self) -> None:
        color = DOT_COLORS.get(self._state, DOT_COLORS["working"])
        if self._state in {"recording", "paused", "transcribing", "working"}:
            heights = (
                (4, 12, 7, 10),
                (9, 5, 13, 6),
                (6, 13, 4, 11),
                (11, 7, 10, 5),
            )[self._anim_phase % 4]
        elif self._state == "handsfree":
            heights = (3, 7, 7, 3)
        else:
            heights = (5, 9, 9, 5)
        for idx, bar_id in enumerate(self._bars):
            h = heights[idx]
            y0 = 8 - h // 2
            y1 = 8 + (h - h // 2)
            x0 = 2 + idx * 5
            self.wave.coords(bar_id, x0, y0, x0 + 3, y1)
            self.wave.itemconfig(bar_id, fill=color)

    def _tick_anim(self) -> None:
        if not self._visible:
            self._anim_after_id = None
            return
        self._anim_phase = (self._anim_phase + 1) % 4
        self._draw_wave()
        if self._state in {"recording", "paused", "transcribing", "working"}:
            self._anim_after_id = self.root.after(140, self._tick_anim)
        else:
            self._anim_after_id = None

    def _reposition(self) -> None:
        self.win.update_idletasks()
        req_w = min(max(self.win.winfo_reqwidth(), 200), 720)
        req_h = max(self.win.winfo_reqheight(), 38)
        sw = self.root.winfo_screenwidth()
        x = max(0, (sw - req_w) // 2)
        y = 14
        self.win.geometry(f"{req_w}x{req_h}+{x}+{y}")

    def show(self, text: str, *, state: str = "working", badge: str = "", auto_hide_ms: int | None = None) -> None:
        if self._hide_after_id is not None:
            try:
                self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
            self._hide_after_id = None
        if self._anim_after_id is not None:
            try:
                self.root.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None

        self._state = state
        self._visible = True
        clipped = text if len(text) <= 72 else text[:69] + "..."
        self.var_text.set(clipped)
        self.var_badge.set(badge)
        if badge:
            badge_bg, badge_fg = BADGE_COLORS.get(state, BADGE_COLORS["idle"])
            self.lbl_badge.configure(bg=badge_bg, fg=badge_fg)
            self.lbl_badge.pack(side="left", padx=(10, 0))
        else:
            self.lbl_badge.pack_forget()
        self._draw_wave()

        self._reposition()
        self.win.deiconify()
        self.win.lift()
        # Flush GDI WM_PAINT BEFORE and AFTER applying layered/click-through attributes
        self.win.update()
        if not self._style_applied:
            make_clickthrough(self.win.winfo_id())
            self._style_applied = True
            self.win.update()

        if state in {"recording", "paused", "transcribing", "working"}:
            self._anim_after_id = self.root.after(140, self._tick_anim)

        if auto_hide_ms is not None and auto_hide_ms > 0:
            self._hide_after_id = self.root.after(auto_hide_ms, self.hide)

    def hide(self) -> None:
        self._visible = False
        if self._anim_after_id is not None:
            try:
                self.root.after_cancel(self._anim_after_id)
            except Exception:
                pass
            self._anim_after_id = None
        if self._hide_after_id is not None:
            try:
                self.root.after_cancel(self._hide_after_id)
            except Exception:
                pass
            self._hide_after_id = None
        self.win.withdraw()
