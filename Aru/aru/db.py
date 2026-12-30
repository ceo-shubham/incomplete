"""Unified SQLite persistence for ARU Jarvis & ZENSTRO Company OS.

Stores:
- Jarvis persistent memory & conversation history
- Multi-agent task runs & audit log
- ZENSTRO Clients & CRM Leads (with Sellbird signal sync)
- ZENSTRO Projects & Milestones/Tasks
- ZENSTRO Finance Ledger (Invoices, Revenue, Expenses)
- Automation Rules / Scheduled Workflows
- Research / Agent-Reach Intel Archive
- Offline Knowledge Chunks + Embeddings
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from aru.config import DB_PATH


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS memory_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL DEFAULT 'general',
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'user',
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_cat_key ON memory_items(category, key);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    agent_id TEXT NOT NULL DEFAULT 'aru_orchestrator',
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    task_text TEXT NOT NULL,
    status TEXT NOT NULL,
    model_used TEXT NOT NULL DEFAULT '',
    tools_used_json TEXT NOT NULL DEFAULT '[]',
    output_summary TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    company TEXT NOT NULL,
    email TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    industry TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT NOT NULL,
    contact_name TEXT NOT NULL DEFAULT '',
    contact_title TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    website TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual',
    signals_json TEXT NOT NULL DEFAULT '[]',
    score INTEGER NOT NULL DEFAULT 50,
    stage TEXT NOT NULL DEFAULT 'new',
    outreach_draft TEXT NOT NULL DEFAULT '',
    approval_status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    client_company TEXT NOT NULL DEFAULT '',
    owner_agent TEXT NOT NULL DEFAULT 'ops_finance_master',
    status TEXT NOT NULL DEFAULT 'active',
    priority TEXT NOT NULL DEFAULT 'medium',
    budget_inr REAL NOT NULL DEFAULT 0,
    deadline TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    assigned_agent TEXT NOT NULL DEFAULT 'aru_orchestrator',
    status TEXT NOT NULL DEFAULT 'todo',
    priority TEXT NOT NULL DEFAULT 'medium',
    due_date TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS finance_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_type TEXT NOT NULL, -- 'income' | 'expense' | 'invoice'
    party TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'operations',
    amount_inr REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'recorded', -- 'recorded' | 'pending' | 'paid'
    reference TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    entry_date TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    agent_id TEXT NOT NULL,
    action_prompt TEXT NOT NULL,
    interval_minutes INTEGER NOT NULL DEFAULT 60,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT NOT NULL DEFAULT '',
    last_status TEXT NOT NULL DEFAULT 'never',
    last_output TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS intel_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    query_or_url TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    raw_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_path TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    embedding_json TEXT NOT NULL DEFAULT '[]',
    content_hash TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_kb_doc_chunk ON knowledge_chunks(doc_path, chunk_index);
"""


class AruDatabase:
    """Thread-safe SQLite data access layer for ARU and ZENSTRO."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ---- Memory & Conversations ----
    def set_memory(self, category: str, key: str, value: str, source: str = "user") -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_items(category, key, value, source, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(category, key) DO UPDATE SET
                    value=excluded.value, source=excluded.source, updated_at=excluded.updated_at
                """,
                (category, key, value, source, utc_now()),
            )

    def get_memories(self, category: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT * FROM memory_items WHERE category = ? ORDER BY updated_at DESC",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM memory_items ORDER BY category, updated_at DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def add_message(self, role: str, content: str, agent_id: str = "aru_orchestrator", metadata: dict | None = None) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO conversations(role, agent_id, content, metadata_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (role, agent_id, content, json.dumps(metadata or {}), utc_now()),
            )
            return int(cur.lastrowid)

    def get_recent_messages(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM conversations ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    # ---- Agent Runs ----
    def log_agent_run(
        self,
        agent_id: str,
        task_text: str,
        status: str,
        model_used: str = "",
        tools_used: list[str] | None = None,
        output_summary: str = "",
        duration_ms: int = 0,
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO agent_runs(agent_id, task_text, status, model_used, tools_used_json, output_summary, duration_ms, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agent_id,
                    task_text[:500],
                    status,
                    model_used,
                    json.dumps(tools_used or []),
                    output_summary[:2000],
                    duration_ms,
                    utc_now(),
                ),
            )
            return int(cur.lastrowid)

    def get_agent_runs(self, limit: int = 40) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM agent_runs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ---- Clients & Leads (CRM + Sellbird) ----
    def add_client(self, name: str, company: str, email: str = "", phone: str = "", industry: str = "", notes: str = "") -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO clients(name, company, email, phone, industry, status, notes, created_at)
                VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
                """,
                (name, company, email, phone, industry, notes, utc_now()),
            )
            return int(cur.lastrowid)

    def list_clients(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM clients ORDER BY id DESC").fetchall()]

    def add_lead(
        self,
        company: str,
        contact_name: str = "",
        contact_title: str = "",
        email: str = "",
        website: str = "",
        source: str = "manual",
        signals: list[str] | None = None,
        score: int = 50,
        stage: str = "new",
        outreach_draft: str = "",
        approval_status: str = "pending",
    ) -> int:
        now = utc_now()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO leads(
                    company, contact_name, contact_title, email, website, source,
                    signals_json, score, stage, outreach_draft, approval_status,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    company,
                    contact_name,
                    contact_title,
                    email,
                    website,
                    source,
                    json.dumps(signals or []),
                    score,
                    stage,
                    outreach_draft,
                    approval_status,
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update_lead(self, lead_id: int, **fields: Any) -> None:
        allowed = {
            "contact_name", "contact_title", "email", "website", "signals_json",
            "score", "stage", "outreach_draft", "approval_status",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        updates["updated_at"] = utc_now()
        cols = ", ".join(f"{k} = ?" for k in updates)
        with self.connect() as conn:
            conn.execute(f"UPDATE leads SET {cols} WHERE id = ?", (*updates.values(), lead_id))

    def list_leads(self, stage: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if stage:
                rows = conn.execute("SELECT * FROM leads WHERE stage = ? ORDER BY score DESC, id DESC", (stage,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM leads ORDER BY score DESC, id DESC").fetchall()
            return [dict(r) for r in rows]

    # ---- Projects & Tasks ----
    def add_project(
        self,
        name: str,
        client_company: str = "",
        owner_agent: str = "ops_finance_master",
        priority: str = "medium",
        budget_inr: float = 0.0,
        deadline: str = "",
        description: str = "",
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO projects(name, client_company, owner_agent, status, priority, budget_inr, deadline, description, created_at)
                VALUES (?, ?, ?, 'active', ?, ?, ?, ?, ?)
                """,
                (name, client_company, owner_agent, priority, budget_inr, deadline, description, utc_now()),
            )
            return int(cur.lastrowid)

    def list_projects(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()]

    def add_task(
        self,
        title: str,
        project_id: int | None = None,
        assigned_agent: str = "aru_orchestrator",
        priority: str = "medium",
        due_date: str = "",
        notes: str = "",
    ) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO tasks(project_id, title, assigned_agent, status, priority, due_date, notes, created_at)
                VALUES (?, ?, ?, 'todo', ?, ?, ?, ?)
                """,
                (project_id, title, assigned_agent, priority, due_date, notes, utc_now()),
            )
            return int(cur.lastrowid)

    def update_task_status(self, task_id: int, status: str) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))

    def list_tasks(self, status: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if status:
                rows = conn.execute("SELECT * FROM tasks WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    # ---- Finance ----
    def add_finance_entry(
        self,
        entry_type: str,
        party: str,
        amount_inr: float,
        category: str = "operations",
        status: str = "recorded",
        reference: str = "",
        notes: str = "",
        entry_date: str | None = None,
    ) -> int:
        now = utc_now()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO finance_entries(entry_type, party, category, amount_inr, status, reference, notes, entry_date, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (entry_type, party, category, amount_inr, status, reference, notes, entry_date or now[:10], now),
            )
            return int(cur.lastrowid)

    def list_finance_entries(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM finance_entries ORDER BY id DESC").fetchall()]

    def finance_summary(self) -> dict[str, float]:
        with self.connect() as conn:
            inc = conn.execute(
                "SELECT COALESCE(SUM(amount_inr), 0) FROM finance_entries WHERE entry_type IN ('income', 'invoice') AND status = 'paid'"
            ).fetchone()[0]
            pending_inv = conn.execute(
                "SELECT COALESCE(SUM(amount_inr), 0) FROM finance_entries WHERE entry_type = 'invoice' AND status = 'pending'"
            ).fetchone()[0]
            exp = conn.execute(
                "SELECT COALESCE(SUM(amount_inr), 0) FROM finance_entries WHERE entry_type = 'expense'"
            ).fetchone()[0]
            return {
                "revenue_inr": float(inc),
                "pending_invoices_inr": float(pending_inv),
                "expenses_inr": float(exp),
                "net_profit_inr": float(inc) - float(exp),
            }

    # ---- Automations ----
    def upsert_automation(
        self,
        name: str,
        agent_id: str,
        action_prompt: str,
        interval_minutes: int = 60,
        enabled: bool = True,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO automations(name, agent_id, action_prompt, interval_minutes, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    agent_id=excluded.agent_id,
                    action_prompt=excluded.action_prompt,
                    interval_minutes=excluded.interval_minutes,
                    enabled=excluded.enabled
                """,
                (name, agent_id, action_prompt, interval_minutes, 1 if enabled else 0, utc_now()),
            )

    def record_automation_run(self, name: str, status: str, output: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE automations SET last_run_at = ?, last_status = ?, last_output = ? WHERE name = ?",
                (utc_now(), status, output[:2000], name),
            )

    def list_automations(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM automations ORDER BY id ASC").fetchall()]

    def toggle_automation(self, name: str, enabled: bool) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE automations SET enabled = ? WHERE name = ?", (1 if enabled else 0, name))

    # ---- Intel Archive ----
    def add_intel(self, channel: str, query_or_url: str, title: str, summary: str, raw: dict | None = None) -> int:
        with self.connect() as conn:
            cur = conn.execute(
                "INSERT INTO intel_items(channel, query_or_url, title, summary, raw_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (channel, query_or_url, title[:300], summary[:4000], json.dumps(raw or {}), utc_now()),
            )
            return int(cur.lastrowid)

    def list_intel(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM intel_items ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]

    # ---- Knowledge Base ----
    def upsert_knowledge_chunk(
        self, doc_path: str, chunk_index: int, content: str, embedding: list[float], content_hash: str
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO knowledge_chunks(doc_path, chunk_index, content, embedding_json, content_hash, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_path, chunk_index) DO UPDATE SET
                    content=excluded.content,
                    embedding_json=excluded.embedding_json,
                    content_hash=excluded.content_hash,
                    updated_at=excluded.updated_at
                """,
                (doc_path, chunk_index, content, json.dumps(embedding), content_hash, utc_now()),
            )

    def list_knowledge_chunks(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM knowledge_chunks ORDER BY doc_path, chunk_index").fetchall()]

    def dashboard_snapshot(self) -> dict[str, Any]:
        with self.connect() as conn:
            return {
                "clients": conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0],
                "leads_total": conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0],
                "leads_pending_approval": conn.execute("SELECT COUNT(*) FROM leads WHERE approval_status = 'pending' AND outreach_draft != ''").fetchone()[0],
                "projects_active": conn.execute("SELECT COUNT(*) FROM projects WHERE status = 'active'").fetchone()[0],
                "tasks_open": conn.execute("SELECT COUNT(*) FROM tasks WHERE status != 'done'").fetchone()[0],
                "automations_enabled": conn.execute("SELECT COUNT(*) FROM automations WHERE enabled = 1").fetchone()[0],
                "intel_count": conn.execute("SELECT COUNT(*) FROM intel_items").fetchone()[0],
                "kb_chunks": conn.execute("SELECT COUNT(*) FROM knowledge_chunks").fetchone()[0],
                "finance": self.finance_summary(),
            }


def seed_zenstro_defaults(db: AruDatabase) -> None:
    """Seed initial ZENSTRO company identity, memory, automations, and starter workspace if empty."""
    memories = db.get_memories("identity")
    if not memories:
        db.set_memory("identity", "owner", "Shubham", "system")
        db.set_memory("identity", "assistant", "ARU (Personal Jarvis & ZENSTRO OS)", "system")
        db.set_memory("identity", "company", "ZENSTRO", "system")
        db.set_memory("identity", "policy", "100% local execution, zero cloud APIs, human-in-the-loop outreach approval", "system")

    if not db.list_automations():
        db.upsert_automation(
            name="Morning Executive Briefing",
            agent_id="aru_orchestrator",
            action_prompt="Summarize open tasks, pending Sellbird outreach approvals, ZENSTRO finance metrics, and system health.",
            interval_minutes=720,
            enabled=True,
        )
        db.upsert_automation(
            name="ZENSTRO Knowledge Base Sync",
            agent_id="memory_master",
            action_prompt="Re-index all documents in company_docs/ into offline semantic memory.",
            interval_minutes=120,
            enabled=True,
        )
        db.upsert_automation(
            name="System Resource & Health Watchdog",
            agent_id="os_master",
            action_prompt="Inspect CPU, RAM, disk, Ollama, and VoiceStudio readiness and log diagnostics.",
            interval_minutes=30,
            enabled=True,
        )
        db.upsert_automation(
            name="Sellbird Lead Pipeline Review",
            agent_id="growth_sellbird_master",
            action_prompt="Review Sellbird leads and summarize prospects awaiting outreach approval.",
            interval_minutes=240,
            enabled=False,
        )
