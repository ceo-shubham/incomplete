"""ARU Core Orchestrator — routes Shubham's requests to the right master agent(s)."""
from __future__ import annotations

import json
import re
from typing import Any

from aru.agents.base import AgentResult, BaseMasterAgent
from aru.bridges.ollama_bridge import OllamaBridge
from aru.db import AruDatabase
from aru.rag import LocalRAGEngine


_MEMORY_RE = re.compile(r"^remember\s+(?:that\s+)?(.+?)(?:\s+is\s+|\s*[:=]\s*)(.+)$", re.IGNORECASE)

_ROUTING_KEYWORDS: list[tuple[str, tuple[str, ...]]] = [
    ("voice_master", ("voicestudio", "voice", "speak ", "say ", "tts", "transcribe", "whisper", "mic")),
    ("growth_sellbird_master", ("sellbird", "lead", "leads", "outreach", "prospect", "cold email", "crm", "discover business")),
    ("ops_finance_master", ("invoice", "finance", "revenue", "expense", "profit", "project", "task", "erp", "xlsx", "excel", "gst")),
    ("brand_content_master", ("pitch deck", "pptx", "proposal", "docx", "brand", "copy", "marketing post")),
    ("intel_master", ("agent-reach", "youtube", "github", "linkedin", "twitter", "instagram", "facebook", "research ", "http://", "https://")),
    ("browser_master", ("playwright", "browser", "chromium", "automate page", "scrape")),
    ("os_master", ("cpu", "ram", "disk", "battery", "volume", "screenshot", "ocr", "clipboard", "open ", "launch ", "organize folder")),
    ("engineer_master", ("code", "bug", "pytest", "test", "refactor", "gravitas", "python", "script", "debug")),
    ("memory_master", ("knowledge", "company_docs", "index docs", "rag", "what do you remember", "memories")),
]


class AruOrchestrator:
    """Routes commands, enriches prompts with offline RAG & memory, and logs conversations."""

    def __init__(
        self,
        *,
        agents: dict[str, BaseMasterAgent],
        db: AruDatabase,
        rag: LocalRAGEngine,
        ollama: OllamaBridge,
    ) -> None:
        self.agents = agents
        self.db = db
        self.rag = rag
        self.ollama = ollama

    def select_agent(self, user_text: str, preferred_agent: str | None = None) -> str:
        if preferred_agent and preferred_agent in self.agents:
            return preferred_agent
        low = user_text.lower()
        for agent_id, keywords in _ROUTING_KEYWORDS:
            if any(kw in low for kw in keywords):
                return agent_id
        # Optional LLM routing if Ollama is warm
        if self.ollama.is_running(timeout=0.5):
            roster = ", ".join(f"{aid} ({a.domain})" for aid, a in self.agents.items())
            res = self.ollama.chat(
                [
                    {
                        "role": "system",
                        "content": f'Pick best agent_id from [{roster}]. Reply JSON: {{"agent_id": "..."}}',
                    },
                    {"role": "user", "content": user_text},
                ],
                tier="fast",
                expect_json=True,
                temperature=0.0,
                timeout=15.0,
            )
            if res["ok"]:
                try:
                    aid = json.loads(res["content"]).get("agent_id", "")
                    if aid in self.agents:
                        return aid
                except Exception:
                    pass
        return "aru_orchestrator"

    def handle(
        self,
        user_text: str,
        *,
        preferred_agent: str | None = None,
        use_llm: bool = True,
    ) -> AgentResult:
        clean = user_text.strip()
        self.db.add_message("user", clean)

        # Direct Jarvis memory capture ("remember my email is ...")
        m = _MEMORY_RE.match(clean)
        if m:
            key = m.group(1).strip()[:80]
            val = m.group(2).strip()
            self.db.set_memory("user_fact", key, val, source="chat")
            reply = f"Saved to permanent Jarvis memory: **{key}** = `{val}`"
            self.db.add_message("assistant", reply, agent_id="memory_master")
            return AgentResult(
                agent_id="memory_master",
                agent_name="Memory & RAG Master",
                ok=True,
                reply=reply,
                model_used="deterministic",
                tools_used=["remember_fact"],
            )

        agent_id = self.select_agent(clean, preferred_agent=preferred_agent)
        agent = self.agents[agent_id]

        # Retrieve relevant offline ZENSTRO docs + memory
        rag_hits = self.rag.query(clean, top_k=3)
        memories = self.db.get_memories()[:8]
        ctx_parts = []
        if memories:
            ctx_parts.append("Saved Memory: " + "; ".join(f"{m['key']}={m['value']}" for m in memories))
        if rag_hits:
            ctx_parts.append("ZENSTRO Docs:\n" + "\n---\n".join(h["content"][:350] for h in rag_hits))
        context = "\n\n".join(ctx_parts)

        result = agent.execute(clean, context=context, use_llm=use_llm)
        self.db.add_message(
            "assistant",
            result.reply,
            agent_id=result.agent_id,
            metadata={"model": result.model_used, "tools": result.tools_used},
        )
        return result
