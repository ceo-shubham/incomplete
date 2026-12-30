"""Gemini delegation bridge tool for ASONE."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from google import genai
from PIL import Image

from asone.config import Settings
from asone.tools.registry import ToolRegistry


def register_gemini_tools(registry: ToolRegistry, settings: Settings) -> None:
    """Register the `ask_gemini` delegation tool."""

    def ask_gemini(
        task: str,
        context: str = "",
        image_path: str | None = None,
    ) -> dict[str, Any]:
        if not settings.gemini_api_key:
            return {
                "ok": False,
                "error": "GEMINI_API_KEY is not set in .env yet. Add your Gemini API key to enable delegation.",
            }

        client = genai.Client(api_key=settings.gemini_api_key)
        prompt = task if not context else f"Context:\n{context}\n\nTask:\n{task}"
        contents: list[Any] = [prompt]

        if image_path:
            img_file = Path(image_path)
            if img_file.exists():
                contents.append(Image.open(img_file))

        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=contents,
        )
        return {"ok": True, "model": settings.gemini_model, "response": (response.text or "").strip()}

    registry.register(
        name="ask_gemini",
        description=(
            "Delegate a task to Gemini (e.g. complex reasoning, email drafting, long research, "
            "or analyzing a screenshot image) and get Gemini's response back."
        ),
        parameters={
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Clear instruction for Gemini."},
                "context": {"type": "string", "description": "Optional background info or text."},
                "image_path": {"type": "string", "description": "Optional path to a screenshot/image to inspect."},
            },
            "required": ["task"],
        },
        handler=ask_gemini,
    )
