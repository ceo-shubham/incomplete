from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aru.runtime import AruRuntime
from aru.ui.main_window import AruMainWindow
import run_aru


def test_pyside6_desktop_cockpit_boots_offscreen(tmp_path: Path) -> None:
    app = QApplication.instance() or QApplication([])
    rt = AruRuntime(db_path=tmp_path / "gui.db")
    win = AruMainWindow(rt)
    assert win.stack.count() == 6
    assert win.agents_table.rowCount() == 10
    assert win.auto_table.rowCount() >= 4
    assert "Clients:" in win.kpi_label.text()
    win.close()
    app.processEvents()


def test_pythonw_none_stdio_handled(monkeypatch, tmp_path: Path) -> None:
    import sys
    import uvicorn
    from aru.server.daemon import create_app

    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(run_aru, "DATA_DIR", tmp_path)
    log_path = run_aru.ensure_stdio()
    assert sys.stdout is not None and sys.stderr is not None
    assert log_path.parent == tmp_path

    # Also ensure uvicorn Config works cleanly with log_config=None even if stdio were None
    rt = AruRuntime(db_path=tmp_path / "daemon.db")
    cfg = uvicorn.Config(create_app(rt), host="127.0.0.1", port=0, log_level="warning", log_config=None, use_colors=False)
    assert cfg.use_colors is False
