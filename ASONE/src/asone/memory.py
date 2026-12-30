"""Persistent SQLite memory and JSONL training-trace logger for ASONE."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class MemoryStore:
    """Stores durable user facts/preferences and conversation traces for QLoRA."""

    def __init__(self, db_path: Path, training_log_path: Path) -> None:
        self.db_path = db_path
        self.training_log_path = training_log_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'general',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def remember(self, key: str, value: str, category: str = "general") -> str:
        """Save or update a durable memory item."""
        now = datetime.now(timezone.utc).isoformat()
        clean_key = key.strip().lower()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memories (key, value, category, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    category = excluded.category,
                    updated_at = excluded.updated_at
                """,
                (clean_key, value.strip(), category.strip() or "general", now),
            )
            conn.commit()
        return f"Remembered '{clean_key}' under '{category}'."

    def recall(self, query: str = "", limit: int = 20) -> list[dict[str, str]]:
        """Search memories by keyword across key, value, and category."""
        q = f"%{query.strip().lower()}%"
        with self._connect() as conn:
            if query.strip():
                rows = conn.execute(
                    """
                    SELECT key, value, category, updated_at
                    FROM memories
                    WHERE lower(key) LIKE ? OR lower(value) LIKE ? OR lower(category) LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (q, q, q, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT key, value, category, updated_at
                    FROM memories
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        return [
            {"key": r[0], "value": r[1], "category": r[2], "updated_at": r[3]}
            for r in rows
        ]

    def forget(self, key: str) -> str:
        """Delete a memory entry by exact key."""
        clean_key = key.strip().lower()
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM memories WHERE key = ?", (clean_key,))
            conn.commit()
        return f"Forgot '{clean_key}'." if cur.rowcount else f"No memory found for '{clean_key}'."

    def log_training_turn(self, messages: list[dict[str, Any]], metadata: dict[str, Any] | None = None) -> None:
        """Append a conversation/tool-use episode to JSONL for custom QLoRA fine-tuning."""
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "messages": messages,
            "metadata": metadata or {},
        }
        self.training_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.training_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
