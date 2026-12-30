"""Tool registry that exposes Python callables as Ollama JSON-schema tools."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class RegisteredTool:
    """Represents a single callable tool and its JSON schema."""

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Any]


class ToolRegistry:
    """Registry and dispatcher for ASONE agent tools."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any],
        handler: Callable[..., Any],
    ) -> None:
        """Register a tool by name with an OpenAI/Ollama-style JSON schema."""
        self._tools[name] = RegisteredTool(
            name=name,
            description=description,
            parameters=parameters,
            handler=handler,
        )

    def ollama_schemas(self) -> list[dict[str, Any]]:
        """Return tool definitions formatted for Ollama `/api/chat`."""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                },
            }
            for tool in self._tools.values()
        ]

    def names(self) -> list[str]:
        """List registered tool names."""
        return sorted(self._tools.keys())

    def execute(self, name: str, arguments: dict[str, Any] | str | None) -> str:
        """Execute a registered tool and return a serialized string result."""
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"ok": False, "error": f"Unknown tool: {name}"})

        parsed_args: dict[str, Any]
        if isinstance(arguments, str):
            try:
                parsed_args = json.loads(arguments) if arguments.strip() else {}
            except json.JSONDecodeError as exc:
                return json.dumps({"ok": False, "error": f"Invalid JSON arguments: {exc}"})
        elif isinstance(arguments, dict):
            parsed_args = arguments
        else:
            parsed_args = {}

        try:
            result = tool.handler(**parsed_args)
        except Exception as exc:
            return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"})

        if isinstance(result, str):
            return result
        return json.dumps(result, ensure_ascii=False, default=str)
