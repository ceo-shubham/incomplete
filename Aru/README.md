# ARU — Shubham's Local Jarvis & ZENSTRO Company OS

100% local-first personal Jarvis and autonomous company operating system for **Shubham** and **ZENSTRO**, built under **Gravitas** engineering discipline with **zero cloud AI APIs**.

## Architecture
- **Native Windows Desktop UI (`aru/ui/main_window.py`)**: PySide6 dark-mode command cockpit with ZENSTRO circular logo (`logo.png`), system tray integration, voice push-to-talk, 10-agent room, ERP/Finance, Sellbird CRM, and automation controls.
- **10 Specialized Master Agents (`aru/agents/registry.py`)**:
  1. `aru_orchestrator` — ARU Core Jarvis & Executive Router
  2. `os_master` — Windows OS, Telemetry, Volume, Clipboard, RapidOCR Screenshots
  3. `browser_master` — Local Playwright Chromium RPA (`d:\Aru\browsers`)
  4. `intel_master` — Agent-Reach Web, GitHub, YouTube & Social Intelligence
  5. `voice_master` — VoiceStudio TTS/Voice Cloning + Offline SAPI5 & Local Faster-Whisper STT
  6. `growth_sellbird_master` — Sellbird Outbound Discovery, Website Signal Profiling & Approval Gate
  7. `ops_finance_master` — ZENSTRO Projects, Tasks, Finance Ledger, PDF Invoices, Excel Exports
  8. `brand_content_master` — Branded DOCX Proposals & PPTX Pitch Decks
  9. `engineer_master` — `qwen3-coder:30b` + Gravitas Engineering & `pytest` Verification
  10. `memory_master` — Offline Semantic RAG (`FastEmbed` + `company_docs/`) & Persistent Memory
- **Local IPC Daemon (`aru/server/daemon.py`)**: Binds strictly to `127.0.0.1:8765` for background workflows and CLI scripts.

## Pre-installed & Local Components
- **Ollama** (`127.0.0.1:11434`, `OLLAMA_NO_CLOUD=true`): `qwen3.5:4b`, `qwen2.5:7b`, `qwen3-coder:30b`, `deepseek-llm:67b`
- **VoiceStudio**: `voicestudio` CLI / local backend (`http://127.0.0.1:3900`) — https://github.com/jamiepine/voicebox (or local VoiceStudio build)
- **Agent-Reach**: `agent-reach` CLI — https://github.com/Panniantong/Agent-Reach
- **Sellbird**: Cloned locally into `integrations/sellbird/` — https://github.com/ethanplusai/sellbird
- **Gravitas**: Global Antigravity rules/skills/CLI — https://github.com/udaysharmadev/Gravitas

## Launch
- Double-click `start_aru.bat` or run:
  ```powershell
  d:\Aru\.venv\Scripts\python.exe d:\Aru\run_aru.py
  ```
- Diagnostics:
  ```powershell
  d:\Aru\.venv\Scripts\python.exe d:\Aru\run_aru.py --doctor
  ```
- Cache local offline Whisper & embedding models inside `d:\Aru\models\`:
  ```powershell
  d:\Aru\.venv\Scripts\python.exe d:\Aru\run_aru.py --warmup
  ```
