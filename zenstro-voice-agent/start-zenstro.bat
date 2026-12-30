@echo off
setlocal
title Zenstro Local Voice Agent
cd /d "C:\Users\VICTUS\.gemini\antigravity\scratch\zenstro-voice-agent"

netstat -ano | findstr /R "127\.0\.0\.1:8000.*LISTENING" >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" "http://127.0.0.1:8000"
    exit /b 0
)

echo ============================================
echo   Starting Zenstro Local WebRTC Voice Agent
echo   Web UI: http://127.0.0.1:8000
echo ============================================
echo.

start /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; for ($i = 0; $i -lt 60; $i++) { try { $c = New-Object System.Net.Sockets.TcpClient('127.0.0.1', 8000); $c.Close(); Start-Process 'http://127.0.0.1:8000'; break } catch { Start-Sleep -Seconds 1 } }"

".venv\Scripts\python.exe" app.py
if errorlevel 1 (
    echo.
    echo [ERROR] Zenstro Voice Agent exited with an error. Make sure Ollama is running.
    pause
)
