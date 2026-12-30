"""Compact always-on floating desktop HUD for ASONE (always listening, always speaking, always watching screen)."""

from __future__ import annotations

import subprocess
import threading
import tkinter as tk
from dataclasses import replace
from tkinter import simpledialog

from asone.cli import build_agent
from asone.config import load_settings
from asone.screen_watcher import ScreenEvent, ScreenWatcher
from asone.tools.google_accounts import GoogleAccountManager
from asone.voice import VoiceInterface


class AsoneFloatingHUD:
    """Small draggable always-on-top floating pill with live voice & screen watch."""

    def __init__(self) -> None:
        self.settings = replace(load_settings(), require_confirmation=False)
        self.watcher = ScreenWatcher(
            self.settings.screenshots_dir,
            interval_seconds=2.0,
            diff_threshold_pct=1.5,
            enabled=True,
            on_change=self._on_screen_change,
        )
        self.brain, self.registry = build_agent(self.settings, watcher=self.watcher)
        self.voice = VoiceInterface(settings=self.settings)
        self.google_mgr = GoogleAccountManager(self.settings)

        self.stop_event = threading.Event()
        self.mic_active = threading.Event()
        self.mic_active.set()  # Always listening by default
        self.mic_pause = threading.Event()
        self.speak_enabled = True
        self.expanded = False
        self.brain_lock = threading.Lock()

        self.root = tk.Tk()
        self.root.title("ASONE")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg="#0d1320")

        screen_w = self.root.winfo_screenwidth()
        self.collapsed_w = 540
        self.collapsed_h = 74
        self.expanded_h = 310
        x_pos = max(20, (screen_w - self.collapsed_w) // 2)
        self.root.geometry(f"{self.collapsed_w}x{self.collapsed_h}+{x_pos}+14")

        self._drag_x = 0
        self._drag_y = 0
        self._build_ui()

        self.watcher.start()
        threading.Thread(target=self._warmup_voice_models, daemon=True).start()
        threading.Thread(target=self._always_listen_loop, daemon=True).start()

    def _build_ui(self) -> None:
        outer = tk.Frame(self.root, bg="#0d1320", highlightbackground="#2563eb", highlightthickness=1)
        outer.pack(fill="both", expand=True)

        top = tk.Frame(outer, bg="#0d1320", padx=10, pady=6)
        top.pack(fill="x")
        top.bind("<ButtonPress-1>", self._start_drag)
        top.bind("<B1-Motion>", self._on_drag)

        self.dot_lbl = tk.Label(top, text="●", fg="#22c55e", bg="#0d1320", font=("Segoe UI", 12, "bold"))
        self.dot_lbl.pack(side="left")

        title = tk.Label(top, text="ASONE", fg="#38bdf8", bg="#0d1320", font=("Segoe UI", 10, "bold"))
        title.pack(side="left", padx=(4, 8))
        title.bind("<ButtonPress-1>", self._start_drag)
        title.bind("<B1-Motion>", self._on_drag)

        self.state_lbl = tk.Label(top, text="Listening...", fg="#cbd5e1", bg="#0d1320", font=("Segoe UI", 9))
        self.state_lbl.pack(side="left", padx=(0, 8))

        # Right-aligned compact pills
        self.close_btn = tk.Button(
            top, text="✕", command=self.terminate, bg="#991b1b", fg="#ffffff",
            relief="flat", font=("Segoe UI", 9, "bold"), width=3, cursor="hand2"
        )
        self.close_btn.pack(side="right", padx=(4, 0))

        self.expand_btn = tk.Button(
            top, text="▾", command=self.toggle_expand, bg="#1e293b", fg="#e2e8f0",
            relief="flat", font=("Segoe UI", 9, "bold"), width=3, cursor="hand2"
        )
        self.expand_btn.pack(side="right", padx=2)

        self.google_btn = tk.Button(
            top, text="G+", command=self.connect_google_popup, bg="#1e293b", fg="#93c5fd",
            relief="flat", font=("Segoe UI", 8, "bold"), width=3, cursor="hand2"
        )
        self.google_btn.pack(side="right", padx=2)

        self.screen_btn = tk.Button(
            top, text="Screen ON", command=self.toggle_screen, bg="#0f766e", fg="#ffffff",
            relief="flat", font=("Segoe UI", 8, "bold"), padx=6, cursor="hand2"
        )
        self.screen_btn.pack(side="right", padx=2)

        self.voice_btn = tk.Button(
            top, text="Voice ON", command=self.toggle_voice, bg="#1d4ed8", fg="#ffffff",
            relief="flat", font=("Segoe UI", 8, "bold"), padx=6, cursor="hand2"
        )
        self.voice_btn.pack(side="right", padx=2)

        self.mic_btn = tk.Button(
            top, text="Mic ON", command=self.toggle_mic, bg="#15803d", fg="#ffffff",
            relief="flat", font=("Segoe UI", 8, "bold"), padx=6, cursor="hand2"
        )
        self.mic_btn.pack(side="right", padx=2)

        # Compact second line: latest transcript / active window
        self.ticker_lbl = tk.Label(
            outer,
            text="Screen watching active • Speak anytime (English / Hinglish)",
            fg="#94a3b8",
            bg="#0d1320",
            anchor="w",
            font=("Segoe UI", 8),
            padx=12,
        )
        self.ticker_lbl.pack(fill="x", pady=(0, 6))

        # Collapsible mini-drawer
        self.drawer = tk.Frame(outer, bg="#090d16", padx=10, pady=6)
        self.log_box = tk.Text(
            self.drawer, height=10, bg="#0f172a", fg="#e2e8f0", relief="flat",
            font=("Segoe UI", 9), wrap="word", state="disabled"
        )
        self.log_box.pack(fill="both", expand=True, pady=(0, 6))

        input_row = tk.Frame(self.drawer, bg="#090d16")
        input_row.pack(fill="x")
        self.entry = tk.Entry(input_row, bg="#1e293b", fg="#f8fafc", insertbackground="#f8fafc", relief="flat", font=("Segoe UI", 9))
        self.entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 6))
        self.entry.bind("<Return>", lambda _e: self._submit_entry())
        tk.Button(
            input_row, text="Send", command=self._submit_entry, bg="#2563eb", fg="#ffffff",
            relief="flat", font=("Segoe UI", 8, "bold"), padx=10, cursor="hand2"
        ).pack(side="right")

    def _start_drag(self, event: tk.Event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event: tk.Event) -> None:
        x = self.root.winfo_x() + event.x - self._drag_x
        y = self.root.winfo_y() + event.y - self._drag_y
        self.root.geometry(f"+{x}+{y}")

    def _set_status(self, text: str, dot_color: str = "#22c55e") -> None:
        self.root.after(0, lambda: (self.state_lbl.config(text=text), self.dot_lbl.config(fg=dot_color)))

    def _set_ticker(self, text: str) -> None:
        short = text.replace("\n", " ").strip()
        if len(short) > 78:
            short = short[:75] + "..."
        self.root.after(0, lambda: self.ticker_lbl.config(text=short))

    def _append_log(self, speaker: str, text: str) -> None:
        def _do() -> None:
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"{speaker}: {text}\n\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.root.after(0, _do)

    def _on_screen_change(self, ev: ScreenEvent) -> None:
        if not self.brain_lock.locked():
            self._set_ticker(f"Seeing: {ev.active_window} ({ev.change_pct:.0f}% change @ {ev.timestamp})")

    def toggle_expand(self) -> None:
        self.expanded = not self.expanded
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if self.expanded:
            self.drawer.pack(fill="both", expand=True)
            self.root.geometry(f"{self.collapsed_w}x{self.expanded_h}+{x}+{y}")
            self.expand_btn.config(text="▴")
        else:
            self.drawer.pack_forget()
            self.root.geometry(f"{self.collapsed_w}x{self.collapsed_h}+{x}+{y}")
            self.expand_btn.config(text="▾")

    def toggle_mic(self) -> None:
        if self.mic_active.is_set():
            self.mic_active.clear()
            self.mic_btn.config(text="Mic OFF", bg="#334155")
            self._set_status("Mic muted", "#64748b")
        else:
            self.mic_active.set()
            self.mic_btn.config(text="Mic ON", bg="#15803d")
            self._set_status("Listening...", "#22c55e")

    def toggle_voice(self) -> None:
        self.speak_enabled = not self.speak_enabled
        if self.speak_enabled:
            self.voice_btn.config(text="Voice ON", bg="#1d4ed8")
        else:
            self.voice_btn.config(text="Voice OFF", bg="#334155")

    def toggle_screen(self) -> None:
        new_state = not self.watcher.enabled
        self.watcher.set_enabled(new_state)
        if new_state:
            self.screen_btn.config(text="Screen ON", bg="#0f766e")
            self._set_ticker("Screen watcher resumed (watching complete screen)")
        else:
            self.screen_btn.config(text="Screen OFF", bg="#334155")
            self._set_ticker("Screen watcher paused by user")

    def connect_google_popup(self) -> None:
        label = simpledialog.askstring("Connect Google Account", "Account label (e.g. personal, work):", initialvalue="personal", parent=self.root)
        if not label:
            return
        self._set_ticker(f"Opening browser to connect Google '{label}'...")
        threading.Thread(target=self._connect_google_worker, args=(label,), daemon=True).start()

    def _connect_google_worker(self, label: str) -> None:
        try:
            res = self.google_mgr.add_account(label)
            msg = f"Connected Google '{res.get('label')}' ({res.get('email')})"
        except Exception as exc:
            msg = f"Google OAuth error: {exc} (Whitelist {self.settings.google_redirect_uri} in Google Cloud)"
        self._set_ticker(msg)
        self._append_log("System", msg)

    def _warmup_voice_models(self) -> None:
        try:
            self.voice._load_whisper()
            self.voice.ensure_omnivoice(timeout_s=90.0)
        except Exception:
            pass

    def _always_listen_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                heard = self.voice.listen_until_utterance(
                    stop_event=self.stop_event,
                    active_event=self.mic_active,
                    pause_event=self.mic_pause,
                )
            except Exception as exc:
                self._set_ticker(f"Mic error: {exc}")
                self.stop_event.wait(1.0)
                continue

            text = heard.strip()
            if len(text) < 2:
                continue
            self._handle_user_input(text)

    def _submit_entry(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        threading.Thread(target=self._handle_user_input, args=(text,), daemon=True).start()

    def _handle_user_input(self, text: str) -> None:
        self.mic_pause.set()
        try:
            with self.brain_lock:
                self._append_log("You", text)
                self._set_ticker(f"You: {text}")
                self._set_status("Thinking...", "#f59e0b")
                reply = self.brain.chat(text)
                self._append_log("ASONE", reply)
                self._set_ticker(f"ASONE: {reply}")
                if self.speak_enabled and reply:
                    self._set_status("Speaking...", "#38bdf8")
                    self.voice.speak(reply)
        except Exception as exc:
            err = f"Error: {exc}"
            self._append_log("ASONE", err)
            self._set_ticker(err)
        finally:
            self.mic_pause.clear()
            if self.mic_active.is_set():
                self._set_status("Listening...", "#22c55e")
            else:
                self._set_status("Mic muted", "#64748b")

    def terminate(self) -> None:
        """Stop all ASONE threads, OmniVoice worker, and Ollama cleanly."""
        self.stop_event.set()
        self.watcher.stop()
        if self.voice._tts_proc is not None and self.voice._tts_proc.poll() is None:
            self.voice._tts_proc.terminate()
        try:
            subprocess.Popen(
                ["taskkill", "/F", "/IM", "ollama.exe"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    """Launch the compact ASONE floating HUD."""
    AsoneFloatingHUD().run()


if __name__ == "__main__":
    main()
