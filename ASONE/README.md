# ASONE — Personal Automated AI Assistant

ASONE is a local-first AI agent powered by **Qwen** (via Ollama) with:
- **Chat & optional Voice interface** (`faster-whisper` + `pyttsx3`)
- **Persistent SQLite memory** + automatic JSONL training log capture
- **Screen vision & Windows desktop/social-media control** (`mss` + `qwen3-vl:2b-instruct` + `pyautogui` with confirmation gate)
- **Resend email sending** (`send_email_resend`)
- **GitHub integration** (`github_list_repos`, `github_list_issues`, `github_create_issue`, `github_read_file`)
- **Multiple Google accounts via OAuth** (`add_google_account`, Gmail, Calendar, Drive)
- **Gemini delegation bridge** (`ask_gemini`)
- **Custom QLoRA fine-tuning pipeline** tuned for 6 GB VRAM (`training/finetune_qwen_qlora.py`)

## Quick Start (Windows)

1. Start Ollama if not already running:
   ```powershell
   ollama serve
   ```
2. Install dependencies with `uv` (Python 3.11):
   ```powershell
   uv sync --extra dev
   ```
   Optional extras:
   - Voice mode: `uv sync --extra voice`
   - QLoRA training: `uv sync --extra train`
3. Add your `GEMINI_API_KEY` inside `.env` (already pre-populated with your Resend, GitHub, and Google OAuth config).
4. Run ASONE:
   ```powershell
   uv run asone
   ```
   Or with voice mode:
   ```powershell
   uv run asone --voice
   ```

## Connecting Multiple Google Accounts

Inside ASONE chat, just ask:
- `"Connect my personal Google account"` (ASONE calls `add_google_account(label="personal")` and opens your browser)
- `"Connect my work Google account"` (saved separately under `secrets/google_tokens/work.json`)

## Custom QLoRA Training

1. Collect normal conversations (automatically logged to `data/training_logs.jsonl`).
2. Build the SFT dataset:
   ```powershell
   uv run python training/prepare_dataset.py
   ```
3. Run 4-bit QLoRA fine-tuning (6 GB VRAM profile):
   ```powershell
   uv run python training/finetune_qwen_qlora.py --base-model Qwen/Qwen2.5-1.5B-Instruct
   ```
