"""Main launcher for ARU • ZENSTRO OS (Native Desktop App + Local IPC Daemon)."""
from __future__ import annotations

import argparse
import ctypes
import json
import sys
import traceback
from pathlib import Path

from aru.config import DATA_DIR
from aru.runtime import AruRuntime
from aru.server.daemon import start_daemon_thread


def ensure_stdio() -> Path:
    """Redirect None stdout/stderr under Windows pythonw.exe to a runtime log."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    log_path = DATA_DIR / "aru_runtime.log"
    if sys.stdout is None or sys.stderr is None:
        log_stream = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_stream
        if sys.stderr is None:
            sys.stderr = log_stream
    return log_path


def main(argv: list[str] | None = None) -> int:
    log_path = ensure_stdio()
    parser = argparse.ArgumentParser(description="ARU • ZENSTRO Local Jarvis & Company OS")
    parser.add_argument("--doctor", action="store_true", help="Print local system & runtime diagnostics JSON and exit")
    parser.add_argument("--warmup", action="store_true", help="Download/cache local Faster-Whisper & FastEmbed models and exit")
    parser.add_argument("--headless", action="store_true", help="Run local IPC daemon & automation scheduler without GUI")
    parser.add_argument("--ask", type=str, default="", help="Execute one command through ARU orchestrator and exit")
    args = parser.parse_args(argv)

    gui_mode = not (args.doctor or args.warmup or args.ask or args.headless)
    runtime = AruRuntime(index_on_init=not gui_mode)

    if args.doctor:
        report = {
            "ollama_running": runtime.ollama.is_running(timeout=1.0),
            "ollama_models": runtime.ollama.list_models(),
            "voice": runtime.voice.status(),
            "agent_reach": runtime.agent_reach.doctor(),
            "sellbird": runtime.sellbird.status(),
            "browser": runtime.browser.status(),
            "dashboard": runtime.db.dashboard_snapshot(),
            "agents": list(runtime.agents.keys()),
        }
        print(json.dumps(report, indent=2, default=str))
        return 0

    if args.warmup:
        emb_res = runtime.rag.warmup_embeddings()
        rag_res = runtime.rag.index_documents()
        wh_res = runtime.voice.warmup_whisper()
        print(json.dumps({"embeddings": emb_res, "rag_index": rag_res, "whisper": wh_res}, indent=2))
        return 0

    if args.ask:
        res = runtime.orchestrator.handle(args.ask, use_llm=True)
        print(json.dumps({
            "ok": res.ok,
            "agent_id": res.agent_id,
            "agent_name": res.agent_name,
            "model_used": res.model_used,
            "tools_used": res.tools_used,
            "reply": res.reply,
        }, indent=2, default=str))
        return 0 if res.ok else 1

    if gui_mode:
        import threading

        threading.Thread(target=runtime.rag.index_documents, name="aru-rag-init", daemon=True).start()

    runtime.scheduler.start(poll_seconds=30.0)
    start_daemon_thread(runtime)

    if args.headless:
        import time

        print(f"ARU • ZENSTRO headless daemon running on http://{runtime.config.daemon_host}:{runtime.config.daemon_port}")
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            runtime.scheduler.stop()
            return 0

    try:
        from PySide6.QtWidgets import QApplication
        from aru.ui.main_window import AruMainWindow

        app = QApplication(sys.argv)
        app.setApplicationName("ARU • ZENSTRO OS")
        win = AruMainWindow(runtime)
        win.showNormal()
        win.raise_()
        win.activateWindow()
        code = app.exec()
        runtime.scheduler.stop()
        return code
    except Exception:
        tb = traceback.format_exc()
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(tb + "\n")
        except OSError:
            pass
        try:
            ctypes.windll.user32.MessageBoxW(0, f"ARU startup error (see {log_path}):\n\n{tb[-800:]}", "ARU • ZENSTRO Error", 0x10)
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
