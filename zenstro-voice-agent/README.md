# Zenstro Local WebRTC Voice Agent

100% free, local AI voice agent pitching **Zenstro (`zenstro.in`)**, capturing caller replies via **Faster-Whisper**, responding via **Ollama (`qwen2.5:7b`)**, and speaking via **Kokoro TTS** over **FastRTC WebRTC**.

## Run Locally
1. Ensure Ollama is running:
   ```powershell
   ollama serve
   ```
2. Start the voice agent:
   ```powershell
   .\.venv\Scripts\python.exe app.py
   ```
3. Open `http://127.0.0.1:8000` in Chrome/Edge, click **Start Voice Call**, speak your reply, and click **End Call & Send Reply**.

## Share Externally (Optional)
WebRTC microphone access requires HTTPS when accessed from another device. Run:
```powershell
ngrok http 8000
```
Share the generated `https://...ngrok-free.app` URL.

## Optional Webhook Forwarding
Set `REPLY_WEBHOOK_URL` before launching `app.py` to automatically POST captured caller replies when a call ends:
```powershell
$env:REPLY_WEBHOOK_URL = "https://your-webhook-url"
.\.venv\Scripts\python.exe app.py
```
Captured replies are also always saved locally to `data/replies.jsonl`.
