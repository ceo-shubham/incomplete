"""Composition root wiring all ARU bridges, 10 master agents, RAG, and scheduler."""
from __future__ import annotations

from pathlib import Path

from aru.agents.orchestrator import AruOrchestrator
from aru.agents.registry import build_agent_registry
from aru.automation.scheduler import AutomationScheduler
from aru.bridges.agent_reach_bridge import AgentReachBridge
from aru.bridges.browser_bridge import BrowserBridge
from aru.bridges.ollama_bridge import OllamaBridge
from aru.bridges.os_bridge import OSBridge
from aru.bridges.sellbird_bridge import SellbirdBridge
from aru.bridges.voicestudio_bridge import VoiceStudioBridge
from aru.config import AruConfig, COMPANY_DOCS_DIR, DB_PATH, get_config
from aru.db import AruDatabase, seed_zenstro_defaults
from aru.rag import LocalRAGEngine


class AruRuntime:
    """Single lifecycle container for ARU & ZENSTRO OS."""

    def __init__(
        self,
        *,
        db_path: Path = DB_PATH,
        docs_dir: Path = COMPANY_DOCS_DIR,
        config: AruConfig | None = None,
        index_on_init: bool = True,
    ) -> None:
        self.config = config or get_config()
        self.db = AruDatabase(db_path=db_path)
        seed_zenstro_defaults(self.db)
        self.rag = LocalRAGEngine(self.db, docs_dir=docs_dir, model_name=self.config.embedding_model)
        if index_on_init:
            self.rag.index_documents()

        self.ollama = OllamaBridge(self.config)
        self.voice = VoiceStudioBridge(self.config)
        self.agent_reach = AgentReachBridge(self.config)
        self.sellbird = SellbirdBridge(self.db, self.ollama)
        self.os_bridge = OSBridge()
        self.browser = BrowserBridge()

        self.agents = build_agent_registry(
            config=self.config,
            db=self.db,
            rag=self.rag,
            ollama=self.ollama,
            voice=self.voice,
            agent_reach=self.agent_reach,
            sellbird=self.sellbird,
            os_bridge=self.os_bridge,
            browser=self.browser,
        )
        self.orchestrator = AruOrchestrator(
            agents=self.agents,
            db=self.db,
            rag=self.rag,
            ollama=self.ollama,
        )
        self.scheduler = AutomationScheduler(self.db, self.orchestrator)
