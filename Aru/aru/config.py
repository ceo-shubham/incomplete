"""Central configuration for ARU & ZENSTRO OS.

Enforces 100% local-first execution (zero cloud LLM APIs), resolves local
directories inside d:\\Aru, and exposes pre-installed tool locations.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
COMPANY_DOCS_DIR = ROOT_DIR / "company_docs"
EXPORTS_DIR = DATA_DIR / "exports"
MODELS_DIR = ROOT_DIR / "models"
WHISPER_MODELS_DIR = MODELS_DIR / "whisper"
EMBED_MODELS_DIR = MODELS_DIR / "embeddings"
BROWSERS_DIR = ROOT_DIR / "browsers"
INTEGRATIONS_DIR = ROOT_DIR / "integrations"
SELLBIRD_REPO_DIR = INTEGRATIONS_DIR / "sellbird"
SELLBIRD_HOME_DIR = DATA_DIR / "sellbird_home"
DB_PATH = DATA_DIR / "aru_zenstro.db"
LOGO_PATH = ROOT_DIR / "logo.png"

# Ensure Playwright uses our local browser directory inside d:\Aru\browsers
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(BROWSERS_DIR))
os.environ.setdefault("HF_HOME", str(MODELS_DIR / "hf_cache"))
os.environ.setdefault("FASTEMBED_CACHE_PATH", str(EMBED_MODELS_DIR))


def ensure_directories() -> None:
    """Create all required local runtime directories."""
    for folder in (
        DATA_DIR,
        COMPANY_DOCS_DIR,
        EXPORTS_DIR,
        MODELS_DIR,
        WHISPER_MODELS_DIR,
        EMBED_MODELS_DIR,
        BROWSERS_DIR,
        SELLBIRD_HOME_DIR,
    ):
        folder.mkdir(parents=True, exist_ok=True)


def _find_binary(name: str, fallbacks: list[Path]) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for candidate in fallbacks:
        if candidate.is_file():
            return str(candidate)
    return None


@dataclass
class AruConfig:
    """Runtime configuration for local models, tools, and ZENSTRO company defaults."""

    owner_name: str = "Shubham"
    assistant_name: str = "ARU"
    company_name: str = "ZENSTRO"
    company_tagline: str = "Autonomous AI & Engineering Solutions"
    company_email: str = "contact@zenstro.local"
    company_location: str = "India"

    ollama_url: str = "http://127.0.0.1:11434"
    voicestudio_url: str = "http://127.0.0.1:3900"
    daemon_host: str = "127.0.0.1"
    daemon_port: int = 8765

    # Local Ollama model routing (installed on machine; zero cloud APIs)
    model_fast: str = "qwen3.5:4b"
    model_balanced: str = "qwen2.5:7b"
    model_coder: str = "qwen3-coder:30b"
    model_deep: str = "deepseek-llm:67b"

    # Local speech & embeddings
    whisper_model_size: str = "small"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    zero_cloud_api: bool = True

    ollama_bin: str | None = field(
        default_factory=lambda: _find_binary(
            "ollama",
            [Path.home() / "AppData/Local/Programs/Ollama/ollama.exe"],
        )
    )
    voicestudio_bin: str | None = field(
        default_factory=lambda: _find_binary(
            "voicestudio",
            [Path.home() / "AppData/Local/Programs/VoiceStudio/resources/cli/voicestudio.exe"],
        )
    )
    voicestudio_app: str | None = field(
        default_factory=lambda: _find_binary(
            "VoiceStudio",
            [Path.home() / "AppData/Local/Programs/VoiceStudio/VoiceStudio.exe"],
        )
    )
    agent_reach_bin: str | None = field(
        default_factory=lambda: _find_binary(
            "agent-reach",
            [Path.home() / ".local/bin/agent-reach.exe"],
        )
    )
    ffmpeg_bin: str | None = field(
        default_factory=lambda: _find_binary("ffmpeg", [])
    )


def get_config() -> AruConfig:
    ensure_directories()
    return AruConfig()
