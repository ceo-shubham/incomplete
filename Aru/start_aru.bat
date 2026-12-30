@echo off
cd /d "%~dp0"
set PLAYWRIGHT_BROWSERS_PATH=%~dp0browsers
set HF_HOME=%~dp0models\hf_cache
set FASTEMBED_CACHE_PATH=%~dp0models\embeddings
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0run_aru.py"
