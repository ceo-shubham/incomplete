@echo off
setlocal
title ZENSTRO Voice Studio (OmniVoice GPU)
cd /d "C:\Users\VICTUS\.gemini\antigravity\scratch\zenstro-voice-studio"

set "PY_EXE=C:\Users\VICTUS\.gemini\antigravity\scratch\OmniVoice\.venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" (
    set "PY_EXE=.venv\Scripts\python.exe"
)

netstat -ano | findstr /R "127\.0\.0\.1:8010.*LISTENING" >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" "http://127.0.0.1:8010"
    exit /b 0
)

echo ========================================================
echo   ZENSTRO Voice Studio - Local OmniVoice GPU TTS
echo   Web UI: http://127.0.0.1:8010
echo ========================================================
echo.

start /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; for ($i = 0; $i -lt 60; $i++) { try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 8010); $c.Close(); Start-Process 'http://127.0.0.1:8010'; break } catch { Start-Sleep -Seconds 1 } }"

"%PY_EXE%" -m app.main
if errorlevel 1 (
    echo.
    echo [ERROR] ZENSTRO Voice Studio exited with an error.
    pause
)
