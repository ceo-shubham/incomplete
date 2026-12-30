"""Registry of ARU's 10 Specialized Master Agents for Shubham & ZENSTRO."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from aru.agents.base import BaseMasterAgent, ToolSpec
from aru.bridges.agent_reach_bridge import AgentReachBridge
from aru.bridges.browser_bridge import BrowserBridge
from aru.bridges.ollama_bridge import OllamaBridge
from aru.bridges.os_bridge import OSBridge
from aru.bridges.sellbird_bridge import SellbirdBridge
from aru.bridges.voicestudio_bridge import VoiceStudioBridge
from aru.company.documents import (
    export_erp_xlsx,
    generate_invoice_pdf,
    generate_pitch_deck_pptx,
    generate_proposal_docx,
)
from aru.config import AruConfig, ROOT_DIR
from aru.db import AruDatabase
from aru.rag import LocalRAGEngine


_URL_RE = re.compile(r"https?://\S+")
_NUM_RE = re.compile(r"\b(\d{1,3})\b")


def build_agent_registry(
    *,
    config: AruConfig,
    db: AruDatabase,
    rag: LocalRAGEngine,
    ollama: OllamaBridge,
    voice: VoiceStudioBridge,
    agent_reach: AgentReachBridge,
    sellbird: SellbirdBridge,
    os_bridge: OSBridge,
    browser: BrowserBridge,
) -> dict[str, BaseMasterAgent]:
    """Instantiate all 10 domain-master agents with real local tools."""

    # 1. OS & Hardware Master
    def route_os(task: str) -> tuple[str, dict[str, Any]] | None:
        low = task.lower()
        if any(k in low for k in ("cpu", "ram", "disk", "battery", "system status", "telemetry", "health")):
            return ("system_telemetry", {})
        if "screenshot" in low or "ocr" in low:
            return ("capture_screen_and_ocr", {})
        if "volume" in low:
            m = _NUM_RE.search(low)
            if m:
                return ("set_volume", {"level_percent": int(m.group(1))})
        if low.startswith(("open ", "launch ", "start ")):
            target = task.split(None, 1)[1].strip()
            return ("launch_app", {"app_name_or_path": target})
        if "clipboard" in low:
            return ("get_clipboard", {})
        return None

    os_master = BaseMasterAgent(
        agent_id="os_master",
        name="OS & Hardware Master",
        title="Windows System & Desktop Control Specialist",
        domain="CPU/RAM/Disk telemetry, app launching, volume, clipboard, OCR screenshots, folder organization",
        model_tier="fast",
        system_prompt="You are ARU's Windows OS & Hardware Master. Use real OS tools and never fabricate metrics.",
        tools=[
            ToolSpec("system_telemetry", "Get live CPU, RAM, disk, battery, and top processes", os_bridge.system_telemetry),
            ToolSpec("launch_app", "Launch a Windows app or file", os_bridge.launch_app, '{"app_name_or_path": "notepad"}'),
            ToolSpec("set_volume", "Set Windows master volume 0-100", os_bridge.set_volume, '{"level_percent": 50}'),
            ToolSpec("get_clipboard", "Read Windows clipboard text", os_bridge.get_clipboard),
            ToolSpec("set_clipboard", "Copy text to clipboard", os_bridge.set_clipboard, '{"text": "..."}'),
            ToolSpec("capture_screen_and_ocr", "Capture screenshot and run local RapidOCR", os_bridge.capture_screen_and_ocr),
            ToolSpec("organize_folder", "Organize folder files by type (dry_run supported)", os_bridge.organize_folder, '{"folder_path": "...", "dry_run": true}'),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_os,
    )

    # 2. Browser & Web RPA Master
    def route_browser(task: str) -> tuple[str, dict[str, Any]] | None:
        m = _URL_RE.search(task)
        if m:
            return ("inspect_page", {"url": m.group(0)})
        if "status" in task.lower():
            return ("browser_status", {})
        return None

    browser_master = BaseMasterAgent(
        agent_id="browser_master",
        name="Browser RPA Master",
        title="Local Chromium Automation & Extraction Specialist",
        domain="Local Playwright Chromium page inspection, screenshots, and web workflow automation",
        model_tier="fast",
        system_prompt="You are ARU's Local Browser RPA Master using Playwright Chromium in d:\\Aru\\browsers.",
        tools=[
            ToolSpec("browser_status", "Check local Playwright Chromium status", browser.status),
            ToolSpec("inspect_page", "Open URL in local headless Chromium and extract text + screenshot", browser.inspect_page, '{"url": "https://example.com"}'),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_browser,
    )

    # 3. Research & Agent-Reach Social Intel Master
    def _intel_read(url: str) -> dict[str, Any]:
        res = agent_reach.read_url(url)
        if res.get("ok"):
            items = res.get("items") or []
            title = items[0].get("title", url) if items else url
            text = items[0].get("text", "") if items else str(res)
            db.add_intel("web_read", url, title, text[:1500], res)
        return res

    def _intel_search(channel: str, query: str) -> dict[str, Any]:
        res = agent_reach.search(channel, query)
        if res.get("ok"):
            items = res.get("items") or []
            summary = "; ".join(str(i.get("title", "")) for i in items[:5]) or "Search complete"
            db.add_intel(channel, query, f"{channel}: {query}", summary, res)
        return res

    def route_intel(task: str) -> tuple[str, dict[str, Any]] | None:
        low = task.lower()
        if "doctor" in low or "channels" in low:
            return ("agent_reach_doctor", {})
        m = _URL_RE.search(task)
        if m:
            url = m.group(0)
            if "youtube.com" in url or "youtu.be" in url:
                return ("youtube_subtitle", {"video_url_or_id": url})
            return ("read_url", {"url": url})
        for ch in ("youtube", "github", "twitter", "linkedin", "instagram", "facebook", "web"):
            if f"{ch} " in low:
                q = task.split(None, 1)[-1]
                return ("search_channel", {"channel": ch, "query": q})
        return None

    intel_master = BaseMasterAgent(
        agent_id="intel_master",
        name="Research & Intel Master",
        title="Agent-Reach Web, GitHub, YouTube & Social Intelligence",
        domain="Public web, YouTube transcripts, GitHub, LinkedIn, Twitter/X intelligence saved to ZENSTRO Intel DB",
        model_tier="balanced",
        system_prompt="You are ARU's Research & Social Intel Master powered by Agent-Reach. Cite only fetched data.",
        tools=[
            ToolSpec("agent_reach_doctor", "Check Agent-Reach channels and installed local browsers", agent_reach.doctor),
            ToolSpec("read_url", "Read any URL via Agent-Reach / Trafilatura and archive to Intel DB", _intel_read, '{"url": "https://..."}'),
            ToolSpec("search_channel", "Search github/youtube/web/linkedin/twitter via Agent-Reach", _intel_search, '{"channel": "github", "query": "local agents"}'),
            ToolSpec("youtube_subtitle", "Fetch YouTube transcript/subtitles locally", agent_reach.youtube_subtitle, '{"video_url_or_id": "..."}'),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_intel,
    )

    # 4. Voice & Comms Master
    def route_voice(task: str) -> tuple[str, dict[str, Any]] | None:
        low = task.lower()
        if "status" in low:
            return ("voice_status", {})
        if "launch" in low or "open voicestudio" in low:
            return ("launch_voicestudio", {})
        if "list voices" in low or "voices" in low:
            return ("list_voices", {})
        if low.startswith(("speak ", "say ")):
            return ("speak_text", {"text": task.split(None, 1)[1]})
        return None

    voice_master = BaseMasterAgent(
        agent_id="voice_master",
        name="Voice & Comms Master",
        title="VoiceStudio TTS/Cloning & Faster-Whisper STT Specialist",
        domain="VoiceStudio integration, offline SAPI5 speech synthesis, local Faster-Whisper mic transcription",
        model_tier="fast",
        system_prompt="You are ARU's Voice & Comms Master managing VoiceStudio and local Whisper STT.",
        tools=[
            ToolSpec("voice_status", "Check VoiceStudio and local Whisper status", voice.status),
            ToolSpec("launch_voicestudio", "Launch VoiceStudio desktop app", voice.launch_app),
            ToolSpec("list_voices", "List available VoiceStudio or Windows SAPI5 voices", voice.list_voices),
            ToolSpec("speak_text", "Speak text aloud and save WAV via VoiceStudio or SAPI5", voice.speak, '{"text": "Hello Shubham"}'),
            ToolSpec("transcribe_audio", "Transcribe an audio file locally", voice.transcribe, '{"audio_path": "..."}'),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_voice,
    )

    # 5. ZENSTRO Growth & Sellbird Sales Master
    def _approve_lead(lead_id: int, approved: bool = True) -> dict[str, Any]:
        db.update_lead(lead_id, approval_status="approved" if approved else "rejected", stage="approved" if approved else "archived")
        return {"ok": True, "lead_id": lead_id, "approval_status": "approved" if approved else "rejected"}

    def route_growth(task: str) -> tuple[str, dict[str, Any]] | None:
        low = task.lower()
        if "status" in low:
            return ("sellbird_status", {})
        m = _URL_RE.search(task)
        if m and ("profile" in low or "analyze" in low or "signal" in low):
            return ("profile_website", {"url": m.group(0)})
        if "list leads" in low or "show leads" in low:
            return ("list_leads", {})
        return None

    growth_sellbird_master = BaseMasterAgent(
        agent_id="growth_sellbird_master",
        name="Sellbird Growth Master",
        title="ZENSTRO Outbound Lead Discovery, Profiling & Outreach",
        domain="Sellbird OpenStreetMap discovery, free HTTP signal profiling, Ollama outreach drafting, human approval gate",
        model_tier="balanced",
        system_prompt="You are ZENSTRO's Sellbird Growth Master. Never send outbound email without Shubham's approval.",
        tools=[
            ToolSpec("sellbird_status", "Check Sellbird workspace, leads, and pending approvals", sellbird.status),
            ToolSpec("discover_osm_leads", "Discover businesses free via OpenStreetMap Overpass", sellbird.discover_osm_businesses, '{"industry_tag": "clinic", "city": "Chandigarh", "limit": 10}'),
            ToolSpec("profile_website", "Profile a company website for buying signals (0 cost)", sellbird.profile_website, '{"url": "https://example.com"}'),
            ToolSpec("draft_outreach", "Draft personalized cold email via local Ollama for approval", sellbird.draft_outreach_for_lead, '{"lead_id": 1}'),
            ToolSpec("list_leads", "List all ZENSTRO CRM leads", db.list_leads),
            ToolSpec("approve_outreach", "Approve or reject a lead outreach draft", _approve_lead, '{"lead_id": 1, "approved": true}'),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_growth,
    )

    # 6. ZENSTRO Operations & Finance Master
    def _record_invoice(client_name: str, client_company: str, description: str, amount_inr: float) -> dict[str, Any]:
        inv = generate_invoice_pdf(
            client_name=client_name,
            client_company=client_company,
            items=[{"description": description, "qty": 1, "rate": float(amount_inr)}],
        )
        entry_id = db.add_finance_entry(
            entry_type="invoice",
            party=client_company,
            amount_inr=inv["total_inr"],
            category="client_billing",
            status="pending",
            reference=inv["invoice_no"],
            notes=description,
        )
        return {**inv, "finance_entry_id": entry_id}

    def route_ops(task: str) -> tuple[str, dict[str, Any]] | None:
        low = task.lower()
        if "finance" in low or "revenue" in low or "profit" in low:
            return ("finance_summary", {})
        if "export" in low and ("excel" in low or "xlsx" in low):
            return ("export_erp_xlsx", {})
        if "snapshot" in low or "dashboard" in low or "overview" in low:
            return ("dashboard_snapshot", {})
        return None

    ops_finance_master = BaseMasterAgent(
        agent_id="ops_finance_master",
        name="Ops & Finance Master",
        title="ZENSTRO Projects, Tasks, Finance Ledger & Invoicing",
        domain="Projects, tasks, revenue/expense ledger, branded ZENSTRO PDF invoices, Excel ERP exports",
        model_tier="balanced",
        system_prompt="You are ZENSTRO's Operations & Finance Master. Keep all financial figures exact.",
        tools=[
            ToolSpec("dashboard_snapshot", "Get live ZENSTRO company metrics", db.dashboard_snapshot),
            ToolSpec("finance_summary", "Get revenue, pending invoices, expenses, and net profit", db.finance_summary),
            ToolSpec("list_projects", "List ZENSTRO projects", db.list_projects),
            ToolSpec("add_project", "Create a ZENSTRO project", db.add_project, '{"name": "...", "client_company": "..."}'),
            ToolSpec("add_task", "Create a task", db.add_task, '{"title": "..."}'),
            ToolSpec("create_invoice", "Generate branded ZENSTRO PDF invoice and record in ledger", _record_invoice, '{"client_name": "...", "client_company": "...", "description": "...", "amount_inr": 25000}'),
            ToolSpec("export_erp_xlsx", "Export Finance, Leads, and Projects to Excel (.xlsx)", lambda: export_erp_xlsx(db)),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_ops,
    )

    # 7. ZENSTRO Content & Brand Master
    def route_brand(task: str) -> tuple[str, dict[str, Any]] | None:
        low = task.lower()
        if "pitch deck" in low or "pptx" in low or "presentation" in low:
            return ("generate_pitch_deck_pptx", {})
        return None

    brand_content_master = BaseMasterAgent(
        agent_id="brand_content_master",
        name="Brand & Content Master",
        title="ZENSTRO Proposals, Pitch Decks & Brand Copy",
        domain="Branded DOCX proposals, PPTX pitch decks with logo.png, marketing & product copy",
        model_tier="balanced",
        system_prompt="You are ZENSTRO's Brand & Content Master. Reflect ZENSTRO's crisp, practical engineering identity.",
        tools=[
            ToolSpec("generate_proposal_docx", "Generate branded ZENSTRO Word (.docx) proposal", generate_proposal_docx, '{"client_company": "Acme", "project_title": "AI Automation", "scope_points": ["Step 1"]}'),
            ToolSpec("generate_pitch_deck_pptx", "Generate ZENSTRO PowerPoint (.pptx) pitch deck", generate_pitch_deck_pptx, '{"deck_title": "ZENSTRO Overview"}'),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_brand,
    )

    # 8. Code & Engineering Master (Gravitas + Qwen3-Coder)
    def _run_pytest() -> dict[str, Any]:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            timeout=120,
        )
        return {"ok": proc.returncode == 0, "returncode": proc.returncode, "output": (proc.stdout + proc.stderr)[-3000:]}

    def _gravitas_decide(signals_json: str = '{"multi_file": false}') -> dict[str, Any]:
        proc = subprocess.run(
            ["gravitas", "decide", "--signals", signals_json],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            timeout=20,
        )
        return {"ok": proc.returncode == 0, "output": proc.stdout.strip() or proc.stderr.strip()}

    def _repo_tree() -> dict[str, Any]:
        files = [str(p.relative_to(ROOT_DIR)) for p in sorted(ROOT_DIR.rglob("*.py")) if ".venv" not in p.parts and "integrations" not in p.parts]
        return {"ok": True, "python_files": files[:100], "total": len(files)}

    engineer_master = BaseMasterAgent(
        agent_id="engineer_master",
        name="Code & Gravitas Master",
        title="Software Engineering, Testing & Gravitas Verification",
        domain="Code architecture (qwen3-coder:30b), Gravitas planning/verification, pytest execution",
        model_tier="coder",
        system_prompt="You are ARU's Code & Engineering Master following Gravitas invariants: read before editing, stay in scope, verify with real test output.",
        tools=[
            ToolSpec("repo_tree", "List ARU Python source files", _repo_tree),
            ToolSpec("run_pytest", "Execute local pytest suite in d:\\Aru", _run_pytest),
            ToolSpec("gravitas_decide", "Run gravitas decide policy planner", _gravitas_decide, '{"signals_json": "{\\"trivial\\": true}"}'),
        ],
        ollama=ollama,
        db=db,
    )

    # 9. Knowledge & Offline RAG Master
    def route_memory(task: str) -> tuple[str, dict[str, Any]] | None:
        low = task.lower()
        if "index" in low or "sync" in low or "reindex" in low:
            return ("index_company_docs", {})
        if "memories" in low or "remembered" in low:
            return ("recall_memories", {})
        return None

    memory_master = BaseMasterAgent(
        agent_id="memory_master",
        name="Memory & RAG Master",
        title="Offline Knowledge Base & Persistent Jarvis Memory",
        domain="Offline FastEmbed/lexical RAG indexing over company_docs/ and persistent memory store",
        model_tier="fast",
        system_prompt="You are ARU's Memory & RAG Master. Ground every answer in indexed ZENSTRO docs and memory.",
        tools=[
            ToolSpec("index_company_docs", "Index company_docs/ into offline knowledge DB", rag.index_documents),
            ToolSpec("search_knowledge", "Search indexed ZENSTRO knowledge base", rag.query, '{"query_text": "ZENSTRO services", "top_k": 5}'),
            ToolSpec("remember_fact", "Save a persistent memory fact for Shubham", lambda key, value, category="general": (db.set_memory(category, key, value), {"ok": True})[1], '{"key": "...", "value": "..."}'),
            ToolSpec("recall_memories", "List saved Jarvis memory items", db.get_memories),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=route_memory,
    )

    # 10. ARU Core Jarvis Orchestrator (also usable directly as an agent)
    def _morning_briefing() -> dict[str, Any]:
        return {
            "ok": True,
            "telemetry": os_bridge.system_telemetry(),
            "company": db.dashboard_snapshot(),
            "sellbird": sellbird.status(),
            "voice": voice.status(),
            "ollama_models": ollama.list_models(),
        }

    aru_orchestrator = BaseMasterAgent(
        agent_id="aru_orchestrator",
        name="ARU Core Jarvis",
        title="Executive Jarvis Router & Multi-Agent Commander",
        domain="Executive briefings, Shubham's personal assistant, multi-agent coordination, company command",
        model_tier="balanced",
        system_prompt=(
            "You are ARU, Shubham's personal Jarvis and Chief AI Officer for his company ZENSTRO. "
            "Be crisp, loyal, practical, and strictly truthful about tool outputs. Zero cloud APIs."
        ),
        tools=[
            ToolSpec("morning_briefing", "Gather full executive briefing across laptop, ZENSTRO ERP, and Sellbird", _morning_briefing),
            ToolSpec("search_knowledge", "Query ZENSTRO company docs", rag.query, '{"query_text": "...", "top_k": 4}'),
        ],
        ollama=ollama,
        db=db,
        deterministic_router=lambda t: ("morning_briefing", {}) if any(k in t.lower() for k in ("briefing", "status report", "jarvis report")) else None,
    )

    return {
        agent.agent_id: agent
        for agent in (
            aru_orchestrator,
            os_master,
            browser_master,
            intel_master,
            voice_master,
            growth_sellbird_master,
            ops_finance_master,
            brand_content_master,
            engineer_master,
            memory_master,
        )
    }
