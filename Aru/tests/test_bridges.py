from __future__ import annotations

from pathlib import Path

from aru.bridges.agent_reach_bridge import AgentReachBridge
from aru.bridges.browser_bridge import BrowserBridge
from aru.bridges.ollama_bridge import OllamaBridge
from aru.bridges.os_bridge import OSBridge
from aru.bridges.sellbird_bridge import SellbirdBridge
from aru.bridges.voicestudio_bridge import VoiceStudioBridge
from aru.config import get_config
from aru.db import AruDatabase


def test_os_telemetry_and_folder_dry_run(tmp_path: Path) -> None:
    osb = OSBridge()
    t = osb.system_telemetry()
    assert t["cpu_cores"] >= 1
    assert t["ram_total_gb"] > 0

    (tmp_path / "sample.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "photo.png").write_bytes(b"PNG")
    plan = osb.organize_folder(str(tmp_path), dry_run=True)
    assert plan["ok"] is True
    assert plan["planned_or_moved"] == 2
    assert (tmp_path / "sample.pdf").exists()


def test_sellbird_workspace_and_human_approval_gate(tmp_path: Path) -> None:
    cfg = get_config()
    db = AruDatabase(db_path=tmp_path / "sb.db")
    ollama = OllamaBridge(cfg)
    ollama.base_url = "http://127.0.0.1:59999"  # force offline deterministic draft test

    sb = SellbirdBridge(db, ollama)
    status = sb.status()
    assert status["repo_present"] is True
    assert status["config_exists"] is True

    lid = db.add_lead(company="ZenTest Labs", contact_name="Aarav", website="https://zentest.example", signals=["NO_ONLINE_BOOKING"])
    draft_res = sb.draft_outreach_for_lead(lid)
    assert draft_res["ok"] is True
    assert "ZENSTRO" in draft_res["draft"]
    lead = db.list_leads()[0]
    assert lead["approval_status"] == "pending"


def test_voice_agent_reach_and_browser_status(tmp_path: Path) -> None:
    cfg = get_config()
    vs = VoiceStudioBridge(cfg)
    assert "offline_tts" in vs.status()

    wav_out = tmp_path / "tts_test.wav"
    tts = vs.speak("ZENSTRO local test.", output_wav=wav_out, play_audio=False)
    assert tts["ok"] is True
    assert wav_out.exists() and wav_out.stat().st_size > 100

    ar = AgentReachBridge(cfg)
    assert ar.bin_path is None or Path(ar.bin_path).exists()

    br = BrowserBridge()
    assert "chromium_installed" in br.status()
