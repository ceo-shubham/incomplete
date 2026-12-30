# ZENSTRO Voice Studio (OmniVoice GPU)

Local, light-mode web text-to-voice studio inspired by **zenstro.in** (`Manrope` + `DM Mono`, `#ffffff` crisp engineering aesthetic), powered by **k2-fsa/OmniVoice** on NVIDIA CUDA GPU.

## Features

- **Upload or Paste Any Script:** `.txt`, `.md`, `.docx`, `.srt`, `.vtt`, `.csv`, `.json`, or direct editing in the Raw Editor.
- **Live Line & Text-Span Playback:**
  - Click `▶` on any individual line for instant GPU playback.
  - Check multiple lines (supports `Shift+Click` range selection or `From–To` range picker) and stream them sequentially live with automatic look-ahead prefetching.
  - Highlight any specific words/phrase with your mouse in either Line Workbench or Raw Editor and click **Play Highlighted Text** to speak only that span.
- **Full Script Conversion & Export:** Play the full script live line-by-line, or stitch all lines into downloadable **WAV (24 kHz)** or **MP3 (192 kbps)** files with configurable pause gaps.
- **OmniVoice GPU Engine:** Supports **Voice Design** (gender, age, pitch, whisper, accent), **Voice Cloning** (upload 3–10s reference clip with optional Whisper auto-transcription), speed & diffusion steps tuning, and disk-backed audio caching.

## Run Locally

Run the studio launcher (reuses your CUDA-enabled `OmniVoice\.venv`):

```powershell
.\start-studio.bat
```

Or launch directly via Python:

```powershell
C:\Users\VICTUS\.gemini\antigravity\scratch\OmniVoice\.venv\Scripts\python.exe -m app.main
```

Open `http://127.0.0.1:8010` in your browser.
