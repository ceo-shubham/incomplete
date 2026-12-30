"""Configuration loader for ASONE."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _as_bool(value: str | None, default: bool = True) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables and `.env`."""

    root_dir: Path
    data_dir: Path
    secrets_dir: Path
    screenshots_dir: Path
    google_tokens_dir: Path
    memory_db_path: Path
    training_log_path: Path

    ai_name: str
    ollama_host: str
    chat_model: str
    vision_model: str
    embed_model: str
    require_confirmation: bool

    resend_api_key: str
    resend_from_email: str
    github_token: str
    google_client_id: str
    google_client_secret: str
    google_redirect_uri: str
    gemini_api_key: str
    gemini_model: str

    omnivoice_python: Path
    omnivoice_url: str
    omnivoice_ref_audio: Path | None
    whisper_model: str
    whisper_language: str
    openwhispr_url: str


def load_settings(project_root: Path | None = None) -> Settings:
    """Load settings from `.env` (if present) and environment variables."""
    root = (project_root or Path(__file__).resolve().parents[2]).resolve()
    load_dotenv(root / ".env", override=False)

    data_dir = root / "data"
    secrets_dir = root / "secrets"
    screenshots_dir = root / "screenshots"
    google_tokens_dir = secrets_dir / "google_tokens"

    for directory in (data_dir, secrets_dir, screenshots_dir, google_tokens_dir):
        directory.mkdir(parents=True, exist_ok=True)

    return Settings(
        root_dir=root,
        data_dir=data_dir,
        secrets_dir=secrets_dir,
        screenshots_dir=screenshots_dir,
        google_tokens_dir=google_tokens_dir,
        memory_db_path=data_dir / "asone_memory.db",
        training_log_path=data_dir / "training_logs.jsonl",
        ai_name=os.getenv("ASONE_NAME", "ASONE").strip() or "ASONE",
        ollama_host=os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/"),
        chat_model=os.getenv("ASONE_CHAT_MODEL", "qwen25-7b-fast:latest").strip(),
        vision_model=os.getenv("ASONE_VISION_MODEL", "qwen3-vl:2b-instruct").strip(),
        embed_model=os.getenv("ASONE_EMBED_MODEL", "nomic-embed-text:latest").strip(),
        require_confirmation=_as_bool(os.getenv("ASONE_REQUIRE_CONFIRMATION"), default=True),
        resend_api_key=os.getenv("RESEND_API_KEY", "").strip(),
        resend_from_email=os.getenv("RESEND_FROM_EMAIL", "ASONE <onboarding@resend.dev>").strip(),
        github_token=os.getenv("GITHUB_TOKEN", "").strip(),
        google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
        google_redirect_uri=os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:8085/").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
        omnivoice_python=Path(
            os.getenv(
                "OMNIVOICE_PYTHON",
                str(root.parent / "OmniVoice" / ".venv" / "Scripts" / "python.exe"),
            )
        ),
        omnivoice_url=os.getenv("OMNIVOICE_URL", "http://127.0.0.1:8002").rstrip("/"),
        omnivoice_ref_audio=(
            Path(ref)
            if (ref := os.getenv(
                "OMNIVOICE_REF_AUDIO",
                str(root.parent / "hindi_samples" / "zenstro_hindi_male_sample.wav"),
            ).strip())
            and Path(ref).exists()
            else None
        ),
        whisper_model=os.getenv("ASONE_WHISPER_MODEL", "Systran/faster-whisper-base.en").strip(),
        whisper_language=os.getenv("ASONE_WHISPER_LANGUAGE", "en").strip() or "en",
        openwhispr_url=os.getenv("OPENWHISPR_URL", "http://127.0.0.1:8178").rstrip("/"),
    )
