import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Database
DB_PATH = DATA_DIR / "zenstro_calls.db"
DATABASE_URL = f"sqlite:///{DB_PATH}"

# AI Models
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base.en")
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "cpu")  # "cuda" if GPU torch available, else "cpu"
WHISPER_COMPUTE = os.getenv("WHISPER_COMPUTE", "int8")
TTS_VOICE = os.getenv("TTS_VOICE", "af_heart")
TTS_SPEED = float(os.getenv("TTS_SPEED", "1.05"))

# Audio Routing: Default system communication devices (Realtek Speakers & AMD Mic Array)
AUDIO_INPUT_DEVICE = os.getenv("AUDIO_INPUT_DEVICE", None)
AUDIO_OUTPUT_DEVICE = os.getenv("AUDIO_OUTPUT_DEVICE", None)

# ADB Wireless Connection
ADB_WIRELESS_HOST = os.getenv("ADB_WIRELESS_HOST", "192.168.0.200:35851")

# Retry & Campaign Logic
MAX_RETRY_ATTEMPTS = int(os.getenv("MAX_RETRY_ATTEMPTS", "3"))
RETRY_DELAY_MINUTES = int(os.getenv("RETRY_DELAY_MINUTES", "60"))

# Notifications (Telegram or Discord)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()

# Cloudflare Tunnel
CLOUDFLARE_TUNNEL_TOKEN = os.getenv("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
