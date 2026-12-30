import json
import httpx
import numpy as np
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro
from config import OLLAMA_URL, OLLAMA_MODEL, WHISPER_MODEL, WHISPER_DEVICE, WHISPER_COMPUTE, TTS_VOICE, TTS_SPEED

class AIEngine:
    def __init__(self):
        print(f"[AIEngine] Loading Faster-Whisper ({WHISPER_MODEL}) on {WHISPER_DEVICE} ({WHISPER_COMPUTE})...")
        self.stt = WhisperModel(WHISPER_MODEL, device=WHISPER_DEVICE, compute_type=WHISPER_COMPUTE)
        
        print("[AIEngine] Loading Kokoro-82M TTS...")
        # kokoro-onnx loads from huggingface cache
        from fastrtc import get_tts_model
        self.tts = get_tts_model("kokoro")
        self.tts_voice = TTS_VOICE
        self.tts_speed = TTS_SPEED
        print("[AIEngine] Models loaded and ready.")

    def transcribe(self, audio_data: np.ndarray, sample_rate: int = 16000) -> str:
        """Transcribes incoming caller speech via Faster-Whisper."""
        if audio_data is None or audio_data.size == 0:
            return ""
        
        arr = np.squeeze(audio_data).astype(np.float32)
        if np.max(np.abs(arr)) > 1.5:
            arr = arr / 32768.0

        rms = float(np.sqrt(np.mean(np.square(arr))))
        if rms < 0.003:
            return ""

        segments, _ = self.stt.transcribe(
            arr,
            beam_size=1,
            vad_filter=True,
            language=None  # Auto-detects English, Hindi, Hinglish seamlessly
        )
        text = " ".join(seg.text.strip() for seg in segments if seg.text.strip()).strip()
        return text

    def synthesize(self, text: str) -> np.ndarray:
        """Synthesizes text into natural 24kHz audio via Kokoro-82M."""
        from fastrtc import KokoroTTSOptions
        opts = KokoroTTSOptions(voice=self.tts_voice, speed=self.tts_speed, lang="en-us")
        chunks = list(self.tts.stream_tts_sync(text, options=opts))
        if not chunks:
            return np.array([], dtype=np.float32)
        return np.concatenate([c[1] for c in chunks])

    def get_intro_pitch(self, client_name: str, client_type: str = "new") -> str:
        """Generates crisp, high-conversion opening script focused on a quick Meet / WhatsApp follow-up."""
        if client_type == "existing":
            return (
                f"Hi {client_name}! This is Zenstro. "
                "Just checking if your team has any new software or AI automations coming up, "
                "or should I send an update over WhatsApp?"
            )
        else:
            return (
                f"Hi {client_name}! Calling from Zenstro. "
                "We build custom websites, web apps, and AI automations in rapid 7-day sprints. "
                "Do you have any tech projects coming up, or would you prefer a quick 10-minute Google Meet or WhatsApp details?"
            )

    def generate_response(self, client_text: str, history: list, client_type: str = "new") -> str:
        """Consults local Ollama LLM to formulate short, natural phone response matching the caller's language."""
        system_prompt = f"""You are a friendly, direct phone assistant from Zenstro (zenstro.in).
Client type is '{client_type}'.
Rules:
1. KEEP IT VERY SHORT (1 to 2 sentences max). People hate long phone chats. The goal is just to propose a quick 10-minute Google Meet or WhatsApp details.
2. LANGUAGE MATCHING: If the caller speaks Hindi or Hinglish, reply in natural conversational Hindi/Hinglish (written in Roman alphabet so the voice engine speaks it naturally, e.g. "Bilkul! Main aapko WhatsApp par details bhej deta hu, ya fir ek quick Google Meet schedule kar lein?"). If English, reply in crisp English.
3. No markdown, no bullet points, no asterisks, no URLs with slashes.
4. Directly acknowledge what the user said, propose the next step (Meet or WhatsApp), and wrap up politely."""

        messages = [{"role": "system", "content": system_prompt}]
        for item in history[-6:]:
            messages.append({"role": item["speaker"], "content": item["text"]})
        messages.append({"role": "user", "content": client_text})

        payload = {
            "model": OLLAMA_MODEL,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": 0.4, "num_predict": 90}
        }

        try:
            r = httpx.post(f"{OLLAMA_URL}/api/chat", json=payload, timeout=25.0)
            if r.status_code == 200:
                reply = r.json().get("message", {}).get("content", "").strip()
                if reply:
                    return reply
        except Exception as e:
            print(f"[AIEngine] Ollama request failed: {e}")

        return "Thank you so much for sharing that! I have saved your reply for the Zenstro team, and you can end the call anytime."

    def analyze_reply(self, full_text: str) -> dict:
        """Uses Ollama to extract structured summary and interest level."""
        prompt = f"""Analyze this phone caller's reply to Zenstro's pitch:
"{full_text}"

Return JSON only with format:
{{
  "summary": "1-sentence summary of what caller said",
  "interest_level": "high" or "medium" or "low" or "not_interested"
}}"""
        try:
            r = httpx.post(f"{OLLAMA_URL}/api/generate", json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "format": "json",
                "stream": False,
                "think": False
            }, timeout=20.0)
            if r.status_code == 200:
                return json.loads(r.json().get("response", "{}"))
        except Exception:
            pass
        return {"summary": full_text[:120], "interest_level": "unknown"}
