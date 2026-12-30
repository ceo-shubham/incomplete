"""Unit and smoke tests for ASONE core modules."""

from __future__ import annotations

import json
from pathlib import Path

from asone.brain import AsoneBrain
from asone.cli import build_agent
from asone.config import load_settings
from asone.memory import MemoryStore
from asone.safety import SafetyGate
from asone.screen_watcher import ScreenWatcher
from asone.tools.email_resend import register_resend_tools
from asone.tools.gemini_bridge import register_gemini_tools
from asone.tools.github_tools import register_github_tools
from asone.tools.google_accounts import GoogleAccountManager, _sanitize_label
from asone.tools.laptop_tools import resolve_user_path
from asone.tools.memory_tools import register_memory_tools
from asone.tools.registry import ToolRegistry
from training.prepare_dataset import build_dataset


def test_memory_store_and_training_log(tmp_path: Path) -> None:
    db_path = tmp_path / "mem.db"
    log_path = tmp_path / "logs.jsonl"
    store = MemoryStore(db_path, log_path)

    store.remember("github_user", "demo-user", category="profile")
    recalled = store.recall("github")
    assert len(recalled) == 1
    assert recalled[0]["value"] == "demo-user"

    store.log_training_turn([{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}])
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1

    assert "Forgot" in store.forget("github_user")
    assert store.recall("github_user") == []


def test_tool_registry_and_safety_gate(tmp_path: Path) -> None:
    registry = ToolRegistry()
    mem = MemoryStore(tmp_path / "mem.db", tmp_path / "logs.jsonl")
    register_memory_tools(registry, mem)

    schemas = registry.ollama_schemas()
    names = {s["function"]["name"] for s in schemas}
    assert {"remember_fact", "recall_facts", "forget_fact"} <= names

    out = registry.execute("remember_fact", '{"key": "city", "value": "Delhi"}')
    assert "Remembered" in out

    deny_gate = SafetyGate(require_confirmation=True, callback=lambda _msg: False)
    assert deny_gate.confirm("delete everything") is False
    allow_gate = SafetyGate(require_confirmation=False)
    assert allow_gate.confirm("anything") is True


def test_google_label_sanitization_and_missing_keys(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    settings = load_settings(tmp_path)
    assert _sanitize_label("My Work #1") == "my_work_1"

    mgr = GoogleAccountManager(settings)
    assert mgr.list_accounts() == []

    reg = ToolRegistry()
    safety = SafetyGate(require_confirmation=False)
    register_resend_tools(reg, settings, safety)
    register_github_tools(reg, settings, safety)
    register_gemini_tools(reg, settings)

    resend_res = json.loads(reg.execute("send_email_resend", {"to": "a@b.com", "subject": "hi", "text": "body"}))
    assert resend_res["ok"] is False

    gh_res = json.loads(reg.execute("github_list_repos", {}))
    assert gh_res["ok"] is False

    gem_res = json.loads(reg.execute("ask_gemini", {"task": "hello"}))
    assert gem_res["ok"] is False


def test_brain_tool_call_loop(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    mem = MemoryStore(settings.memory_db_path, settings.training_log_path)
    reg = ToolRegistry()
    register_memory_tools(reg, mem)

    brain = AsoneBrain(settings=settings, memory=mem, registry=reg)
    responses = iter(
        [
            {
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"function": {"name": "remember_fact", "arguments": {"key": "ai_name", "value": "ASONE"}}}
                    ],
                }
            },
            {
                "message": {
                    "role": "assistant",
                    "content": "Saved your AI name as ASONE.",
                }
            },
        ]
    )
    brain._call_ollama = lambda _msgs: next(responses)  # type: ignore[method-assign]

    reply = brain.chat("Remember that my AI name is ASONE")
    assert "ASONE" in reply
    assert mem.recall("ai_name")[0]["value"] == "ASONE"


def test_prepare_dataset(tmp_path: Path) -> None:
    seed = tmp_path / "seed.jsonl"
    logs = tmp_path / "logs.jsonl"
    out = tmp_path / "out.jsonl"
    seed.write_text(
        json.dumps({"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]}) + "\n",
        encoding="utf-8",
    )
    count = build_dataset(seed, logs, out)
    assert count == 1
    assert out.exists()


def test_build_agent_registers_all_tools(tmp_path: Path) -> None:
    settings = load_settings(tmp_path)
    brain, registry = build_agent(settings)
    assert isinstance(brain, AsoneBrain)
    expected_tools = {
        "remember_fact",
        "recall_facts",
        "forget_fact",
        "send_email_resend",
        "github_list_repos",
        "list_google_accounts",
        "add_google_account",
        "gmail_send_message",
        "ask_gemini",
        "capture_screen",
        "inspect_screen",
        "inspect_ui_elements",
        "open_url_or_app",
        "desktop_action",
        "fs_list_dir",
        "fs_read_file",
        "fs_write_file",
        "fs_search_files",
        "fs_manage",
        "app_list_installed",
        "app_launch",
        "win_list_windows",
        "win_control",
        "clipboard_get",
        "clipboard_set",
        "system_info",
        "run_powershell",
    }
    assert expected_tools <= set(registry.names())


def test_laptop_file_tools_and_dataset_with_tool_calls(tmp_path: Path) -> None:
    assert resolve_user_path("desktop") == Path.home() / "Desktop"
    settings = load_settings(tmp_path)
    settings = settings.__class__(**{**settings.__dict__, "require_confirmation": False})
    _, registry = build_agent(settings)

    target = tmp_path / "demo" / "hello.txt"
    write_res = json.loads(registry.execute("fs_write_file", {"path": str(target), "content": "ASONE test\n"}))
    assert write_res["ok"] is True

    read_res = json.loads(registry.execute("fs_read_file", {"path": str(target)}))
    assert "ASONE test" in read_res["content"]

    search_res = json.loads(registry.execute("fs_search_files", {"root": str(tmp_path), "query": "hello"}))
    assert len(search_res["matches"]) == 1

    seed = tmp_path / "seed.jsonl"
    logs = tmp_path / "logs.jsonl"
    out = tmp_path / "out.jsonl"
    seed.write_text(
        json.dumps(
            {
                "messages": [
                    {"role": "user", "content": "list desktop"},
                    {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "fs_list_dir", "arguments": {"path": "desktop"}}}]},
                    {"role": "tool", "content": "{\"ok\": true}"},
                    {"role": "assistant", "content": "Listed Desktop."},
                ]
            }
        )
        + "\n",
        encoding="utf-8",
    )
    assert build_dataset(seed, logs, out) == 1
    assert "<tool_call>" in out.read_text(encoding="utf-8")


def test_screen_watcher_and_fixed_google_redirect_uri(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "demo-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "demo-client-secret")
    settings = load_settings(tmp_path)
    mgr = GoogleAccountManager(settings)
    cfg = mgr._client_config()
    assert cfg["installed"]["redirect_uris"][0] == "http://localhost:8085/"

    watcher = ScreenWatcher(tmp_path / "shots", enabled=True)
    watcher._capture_once()
    assert (tmp_path / "shots" / "latest.png").exists()
    assert "LIVE SCREEN WATCHER: ON" in watcher.live_context_summary()
    watcher.set_enabled(False)
    assert watcher.live_context_summary() == ""

    brain, reg = build_agent(settings, watcher=watcher)
    assert "get_screen_changes" in reg.names()
    watcher.set_enabled(True)

    captured_system = []

    def fake_ollama(msgs):
        return {"message": {"role": "assistant", "content": "ok"}}

    brain._call_ollama = fake_ollama  # type: ignore[method-assign]
    assert brain.chat("check") == "ok"
    captured_system.append(brain.history[0]["content"])
    assert "LIVE SCREEN WATCHER" not in captured_system[0]

    import asone.hud  # noqa: F401


def test_voice_normalization_rejects_silence_and_boosts_quiet_speech(tmp_path: Path) -> None:
    import numpy as np
    from asone.voice import VoiceInterface

    settings = load_settings(tmp_path)
    assert settings.whisper_language == "en"
    v = VoiceInterface(settings=settings)
    assert v._normalize_to_wav(np.zeros(1600, dtype=np.float32)) is None

    quiet = np.sin(np.linspace(0, 50, 3200, dtype=np.float32)) * 0.015
    wav_bytes = v._normalize_to_wav(quiet)
    assert wav_bytes is not None and len(wav_bytes) > 44
