"""Memory tools registered for ASONE."""

from __future__ import annotations

from asone.memory import MemoryStore
from asone.tools.registry import ToolRegistry


def register_memory_tools(registry: ToolRegistry, memory: MemoryStore) -> None:
    """Register persistent memory tools on the given registry."""
    registry.register(
        name="remember_fact",
        description="Save a durable fact, user preference, contact, or routine to ASONE's local memory.",
        parameters={
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Short unique identifier, e.g. 'preferred_email'."},
                "value": {"type": "string", "description": "Value or fact to store."},
                "category": {"type": "string", "description": "Category like 'profile', 'contacts', or 'workflow'."},
            },
            "required": ["key", "value"],
        },
        handler=lambda key, value, category="general": memory.remember(key, value, category),
    )

    registry.register(
        name="recall_facts",
        description="Search ASONE's local memory by keyword. Leave query empty to list recent memories.",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Optional search keyword."},
                "limit": {"type": "integer", "description": "Maximum number of items to return."},
            },
        },
        handler=lambda query="", limit=20: {"memories": memory.recall(query=query, limit=limit)},
    )

    registry.register(
        name="forget_fact",
        description="Delete a saved memory item by exact key.",
        parameters={
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "Exact memory key to delete."},
            },
            "required": ["key"],
        },
        handler=lambda key: memory.forget(key),
    )
