"""Base abstractions for ARU's specialized master agents."""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from aru.bridges.ollama_bridge import OllamaBridge
from aru.db import AruDatabase


@dataclass
class ToolSpec:
    name: str
    description: str
    handler: Callable[..., Any]
    arg_hint: str = "{}"


@dataclass
class AgentResult:
    agent_id: str
    agent_name: str
    ok: bool
    reply: str
    model_used: str = ""
    tools_used: list[str] = field(default_factory=list)
    tool_outputs: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0


class BaseMasterAgent:
    """Domain-master agent equipped with real local tools and Ollama reasoning."""

    def __init__(
        self,
        *,
        agent_id: str,
        name: str,
        title: str,
        domain: str,
        model_tier: str,
        system_prompt: str,
        tools: list[ToolSpec],
        ollama: OllamaBridge,
        db: AruDatabase,
        deterministic_router: Callable[[str], tuple[str, dict[str, Any]] | None] | None = None,
    ) -> None:
        self.agent_id = agent_id
        self.name = name
        self.title = title
        self.domain = domain
        self.model_tier = model_tier
        self.system_prompt = system_prompt
        self.tools = {t.name: t for t in tools}
        self.ollama = ollama
        self.db = db
        self.deterministic_router = deterministic_router

    def describe(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "name": self.name,
            "title": self.title,
            "domain": self.domain,
            "model_tier": self.model_tier,
            "tools": [{"name": t.name, "description": t.description} for t in self.tools.values()],
        }

    def run_tool(self, tool_name: str, **kwargs: Any) -> Any:
        spec = self.tools.get(tool_name)
        if spec is None:
            return {"ok": False, "error": f"Unknown tool {tool_name!r} for {self.agent_id}"}
        return spec.handler(**kwargs)

    def _plan_with_ollama(self, task: str, context: str = "") -> dict[str, Any]:
        tool_list = "\n".join(
            f"- {t.name}: {t.description} | args={t.arg_hint}"
            for t in self.tools.values()
        )
        prompt = (
            f"Task from Shubham (ZENSTRO): {task}\n"
            f"{f'Context:\n{context}\n' if context else ''}"
            f"Available local tools:\n{tool_list or '- none'}\n\n"
            "Respond ONLY with valid JSON: "
            '{"tool": "<tool_name_or_empty>", "args": {}, "direct_reply": "<concise answer if no tool needed>"}'
        )
        res = self.ollama.chat(
            [
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": prompt},
            ],
            tier=self.model_tier,
            expect_json=True,
            temperature=0.2,
            timeout=90.0,
        )
        if not res["ok"] or not res["content"]:
            return {"ok": False, "model": res.get("model", ""), "error": res.get("error", "")}
        try:
            parsed = json.loads(res["content"])
            if isinstance(parsed, dict):
                return {"ok": True, "model": res["model"], "plan": parsed}
        except json.JSONDecodeError:
            pass
        return {"ok": True, "model": res["model"], "plan": {"tool": "", "args": {}, "direct_reply": res["content"]}}

    def _summarize_tool_output(self, task: str, tool_name: str, output: Any) -> tuple[str, str]:
        compact = json.dumps(output, indent=2, default=str)[:3000]
        res = self.ollama.chat(
            [
                {"role": "system", "content": self.system_prompt},
                {
                    "role": "user",
                    "content": (
                        f"Task: {task}\nTool executed: {tool_name}\nObserved tool output:\n{compact}\n\n"
                        "Summarize clearly for Shubham using ONLY facts from the observed tool output."
                    ),
                },
            ],
            tier=self.model_tier,
            temperature=0.25,
            timeout=90.0,
        )
        if res["ok"] and res["content"].strip():
            return res["content"].strip(), res["model"]
        return f"[{self.name}] Executed `{tool_name}`:\n{compact}", "deterministic"

    def execute(self, task: str, context: str = "", use_llm: bool = True) -> AgentResult:
        t0 = time.perf_counter()
        tools_used: list[str] = []
        tool_outputs: dict[str, Any] = {}
        model_used = "deterministic"
        reply = ""
        ok = True

        # 1. Deterministic fast-path for unambiguous local commands
        chosen_tool: str | None = None
        chosen_args: dict[str, Any] = {}
        if self.deterministic_router:
            routed = self.deterministic_router(task)
            if routed:
                chosen_tool, chosen_args = routed

        # 2. Local Ollama planning if no deterministic fast-path matched
        if chosen_tool is None and use_llm and self.ollama.is_running(timeout=0.8):
            planned = self._plan_with_ollama(task, context=context)
            if planned.get("ok"):
                model_used = planned.get("model", "")
                plan = planned["plan"]
                candidate = str(plan.get("tool") or "").strip()
                if candidate in self.tools:
                    chosen_tool = candidate
                    raw_args = plan.get("args")
                    if isinstance(raw_args, dict):
                        chosen_args = raw_args
                else:
                    reply = str(plan.get("direct_reply") or "").strip()

        # 3. Execute selected tool and ground the final reply in observed output
        if chosen_tool and chosen_tool in self.tools:
            tools_used.append(chosen_tool)
            try:
                out = self.tools[chosen_tool].handler(**chosen_args)
            except TypeError:
                out = self.tools[chosen_tool].handler()
            except Exception as exc:
                out = {"ok": False, "error": str(exc)}
                ok = False
            tool_outputs[chosen_tool] = out
            if isinstance(out, dict) and out.get("ok") is False:
                ok = False
            if use_llm and self.ollama.is_running(timeout=0.6):
                reply, model_used = self._summarize_tool_output(task, chosen_tool, out)
            else:
                reply = f"[{self.name}] `{chosen_tool}` result:\n{json.dumps(out, indent=2, default=str)}"
        elif not reply:
            if use_llm and self.ollama.is_running(timeout=0.6):
                res = self.ollama.chat(
                    [
                        {"role": "system", "content": self.system_prompt},
                        {"role": "user", "content": f"{context}\n\n{task}".strip()},
                    ],
                    tier=self.model_tier,
                )
                if res["ok"]:
                    model_used = res["model"]
                    reply = res["content"].strip()
                else:
                    ok = False
                    reply = f"[{self.name}] Local Ollama error: {res.get('error')}"
            else:
                reply = (
                    f"[{self.name}] Ready in {self.domain}. Available tools: "
                    + ", ".join(self.tools.keys())
                    + ". (Start local Ollama for free-form LLM reasoning.)"
                )

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        self.db.log_agent_run(
            agent_id=self.agent_id,
            task_text=task,
            status="ok" if ok else "error",
            model_used=model_used,
            tools_used=tools_used,
            output_summary=reply,
            duration_ms=elapsed_ms,
        )
        return AgentResult(
            agent_id=self.agent_id,
            agent_name=self.name,
            ok=ok,
            reply=reply,
            model_used=model_used,
            tools_used=tools_used,
            tool_outputs=tool_outputs,
            duration_ms=elapsed_ms,
        )
