"""Unit and API integration tests for ZENSTRO Voice Studio."""

from __future__ import annotations

import io
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.audio_utils import (
    decode_audio_to_mono_16k,
    export_audio_file,
    pcm_to_wav_bytes,
    read_wav_bytes,
    stitch_audio_segments,
    wav_bytes_duration,
)
from app.main import create_app
from app.text_parser import parse_uploaded_document, segment_text_into_lines
from app.tts_engine import OmniVoiceService, SynthesisParams


class _FakeOmniVoiceModel:
    """Deterministic lightweight mock matching OmniVoice's inference contract."""

    def __init__(self) -> None:
        self.sampling_rate = 24000
        self.device_name = "mock:0"
        self.device_label = "Mock CUDA Device"
        self.generate_calls = 0
        self.prompt_calls = 0

    def create_voice_clone_prompt(
        self, ref_audio: str, ref_text: str | None = None, preprocess_prompt: bool = True
    ) -> SimpleNamespace:
        self.prompt_calls += 1
        return SimpleNamespace(
            ref_audio=ref_audio,
            ref_text=ref_text or "Auto transcribed sample.",
            ref_rms=0.1,
        )

    def generate(self, text: str, **kwargs) -> list[np.ndarray]:
        self.generate_calls += 1
        duration_s = max(0.15, min(1.5, len(text) * 0.02))
        t = np.linspace(0, duration_s, int(self.sampling_rate * duration_s), endpoint=False)
        tone = 0.25 * np.sin(2 * np.pi * 440.0 * t).astype(np.float32)
        return [tone]

    def transcribe(self, audio) -> str:
        return "Hello from Zenstro live dictation."


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    xml_paras = "".join(
        f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs
    )
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{xml_paras}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


def _make_wav_bytes(duration_s: float = 0.3, sr: int = 24000) -> bytes:
    t = np.linspace(0, duration_s, int(sr * duration_s), endpoint=False)
    wave = (0.2 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)
    return pcm_to_wav_bytes(wave, sr)


class TextParserTests(unittest.TestCase):
    def test_parses_srt_and_markdown_and_docx(self) -> None:
        srt = "1\n00:00:01,000 --> 00:00:03,500\nHello world.\n\n2\n00:00:04,000 --> 00:00:06,000\n<i>Second line</i>\n"
        self.assertEqual(parse_uploaded_document("caps.srt", srt.encode()), "Hello world.\nSecond line")

        md = "# Heading One\n\n- **Bold point** with [a link](https://zenstro.in)\n"
        self.assertEqual(parse_uploaded_document("notes.md", md.encode()), "Heading One\nBold point with a link")

        docx_bytes = _make_docx_bytes(["First paragraph.", "Second paragraph."])
        self.assertEqual(parse_uploaded_document("script.docx", docx_bytes), "First paragraph.\nSecond paragraph.")

    def test_rejects_unsupported_and_empty(self) -> None:
        with self.assertRaises(ValueError):
            parse_uploaded_document("empty.txt", b"")
        with self.assertRaises(ValueError):
            parse_uploaded_document("bad.exe", b"binary")

    def test_segments_english_and_hindi_sentences(self) -> None:
        text = "First sentence. Second sentence!\nपहला वाक्य। दूसरा वाक्य!"
        lines_raw = segment_text_into_lines(text, split_sentences=False)
        self.assertEqual(len(lines_raw), 2)

        lines_split = segment_text_into_lines(text, split_sentences=True)
        self.assertEqual(
            [l["text"] for l in lines_split],
            ["First sentence.", "Second sentence!", "पहला वाक्य।", "दूसरा वाक्य!"],
        )


class AudioUtilsTests(unittest.TestCase):
    def test_stitch_and_export_wav_and_mp3(self) -> None:
        sr = 24000
        seg1 = np.ones(2400, dtype=np.float32) * 0.5
        seg2 = np.ones(2400, dtype=np.float32) * 0.5
        combined = stitch_audio_segments([seg1, seg2], sample_rate=sr, gap_ms=100)
        self.assertEqual(len(combined), 2400 + 2400 + 2400)

        with tempfile.TemporaryDirectory() as tmp:
            wav_path = export_audio_file(combined, sr, Path(tmp) / "out.wav", fmt="wav")
            self.assertTrue(wav_path.exists())
            decoded, decoded_sr = read_wav_bytes(wav_path.read_bytes())
            self.assertEqual(decoded_sr, sr)
            self.assertEqual(len(decoded), len(combined))

            mp3_path = export_audio_file(combined, sr, Path(tmp) / "out.mp3", fmt="mp3")
            self.assertTrue(mp3_path.exists())
            self.assertGreater(mp3_path.stat().st_size, 500)


class ApiIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.fake_model = _FakeOmniVoiceModel()
        self.service = OmniVoiceService(
            data_dir=Path(self.tmp_dir.name),
            auto_load=False,
            model_loader=lambda: self.fake_model,
        )
        self.service._ensure_model_loaded()
        self.client = TestClient(create_app(tts_service=self.service))

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_health_meta_and_upload(self) -> None:
        h = self.client.get("/api/health").json()
        self.assertTrue(h["ready"])
        self.assertEqual(h["status"], "ready")

        m = self.client.get("/api/meta").json()
        self.assertIn("English", m["languages"])
        self.assertIn("Hindi", m["languages"])

        res = self.client.post(
            "/api/parse-file",
            files={"file": ("demo.txt", b"Line one.\nLine two.", "text/plain")},
            data={"split_sentences": "false"},
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(len(body["lines"]), 2)

    def test_line_synthesis_and_cache_hit(self) -> None:
        payload = {
            "text": "Testing line playback on GPU.",
            "mode": "design",
            "language": "English",
            "gender": "Male",
            "age": "Young Adult",
            "pitch": "Moderate Pitch",
            "style": "Default",
            "accent": "Indian Accent",
            "speed": 1.0,
            "num_step": 16,
        }
        r1 = self.client.post("/api/synthesize/line", json=payload)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.headers["X-Cache-Hit"], "false")
        self.assertGreater(wav_bytes_duration(r1.content), 0.1)
        self.assertEqual(self.fake_model.generate_calls, 1)

        r2 = self.client.post("/api/synthesize/line", json=payload)
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.headers["X-Cache-Hit"], "true")
        self.assertEqual(self.fake_model.generate_calls, 1)

    def test_voice_clone_upload_and_batch_export(self) -> None:
        wav_bytes = _make_wav_bytes()
        clone_res = self.client.post(
            "/api/voices/clone",
            files={"audio": ("ref.wav", wav_bytes, "audio/wav")},
            data={"name": "Studio Voice", "ref_text": "Sample ref", "auto_transcribe": "false"},
        )
        self.assertEqual(clone_res.status_code, 200)
        voice_id = clone_res.json()["voice"]["voice_id"]

        job_res = self.client.post(
            "/api/jobs/full",
            json={
                "lines": ["First line.", "Second line."],
                "mode": "clone",
                "voice_id": voice_id,
                "language": "English",
                "gap_ms": 150,
                "export_format": "wav",
                "title": "Test Clone Export",
            },
        )
        self.assertEqual(job_res.status_code, 200)
        job_id = job_res.json()["job_id"]

        final_job = None
        for _ in range(40):
            poll = self.client.get(f"/api/jobs/{job_id}").json()
            self.assertLess(poll["elapsed_s"], 60.0)
            if poll["status"] in ("done", "error", "cancelled"):
                final_job = poll
                break
            time.sleep(0.05)

        self.assertIsNotNone(final_job)
        self.assertEqual(final_job["status"], "done")
        self.assertLess(final_job["elapsed_s"], 60.0)
        self.assertEqual(final_job["completed_lines"], 2)
        self.assertEqual(self.fake_model.prompt_calls, 1)

        dl = self.client.get(final_job["export_url"])
        self.assertEqual(dl.status_code, 200)
        self.assertGreater(len(dl.content), 1000)

    def test_stt_transcribe_and_silence_filter(self) -> None:
        silent_wav = pcm_to_wav_bytes(np.zeros(8000, dtype=np.float32), 16000)
        r_silent = self.client.post(
            "/api/stt/transcribe",
            files={"audio": ("quiet.wav", silent_wav, "audio/wav")},
            data={"language": "Auto"},
        )
        self.assertEqual(r_silent.status_code, 200)
        self.assertTrue(r_silent.json()["silent"])
        self.assertEqual(r_silent.json()["text"], "")

        speech_wav = _make_wav_bytes(duration_s=0.4, sr=24000)
        decoded_16k = decode_audio_to_mono_16k(speech_wav, "speech.wav")
        self.assertEqual(decoded_16k.dtype, np.float32)
        self.assertAlmostEqual(len(decoded_16k) / 16000.0, 0.4, delta=0.05)

        r_speech = self.client.post(
            "/api/stt/transcribe",
            files={"audio": ("speech.wav", speech_wav, "audio/wav")},
            data={"language": "English"},
        )
        self.assertEqual(r_speech.status_code, 200)
        body = r_speech.json()
        self.assertFalse(body["silent"])
        self.assertEqual(body["text"], "Hello from Zenstro live dictation.")


if __name__ == "__main__":
    unittest.main()
