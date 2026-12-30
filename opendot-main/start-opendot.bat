@echo off
title OpenDot - Local Voice Agent Platform
cd /d "C:\Users\VICTUS\.gemini\antigravity\scratch\opendot-main"

echo ========================================================
echo   OpenDot - Voice Agents on Real Devices
echo   Web Console: http://localhost:5173
echo   Voice Runtime: http://localhost:8787
echo ========================================================
echo.

docker info >nul 2>&1
if errorlevel 1 (
    echo Starting Docker Desktop...
    if exist "C:\Users\VICTUS\AppData\Local\Programs\DockerDesktop\Docker Desktop.exe" (
        start "" "C:\Users\VICTUS\AppData\Local\Programs\DockerDesktop\Docker Desktop.exe"
    ) else (
        echo [ERROR] Docker Desktop not found. Please start Docker Desktop manually.
        pause
        exit /b 1
    )
    echo Waiting for Docker daemon to become ready...
    powershell -NoProfile -Command "for ($i = 0; $i -lt 90; $i++) { docker info *> $null; if ($LASTEXITCODE -eq 0) { exit 0 }; Start-Sleep -Seconds 2 }; exit 1"
    if errorlevel 1 (
        echo [ERROR] Docker daemon did not start in time.
        pause
        exit /b 1
    )
)

echo Docker is ready. Starting OpenDot containers...
echo Browser will open automatically once http://localhost:5173 is ready.
echo.

start /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 3; for ($i = 0; $i -lt 180; $i++) { try { $r = Invoke-WebRequest -Uri 'http://localhost:5173' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) { Start-Process 'http://localhost:5173'; break } } catch {}; Start-Sleep -Seconds 2 }"

docker compose up --build
if errorlevel 1 (
    echo.
    echo [ERROR] OpenDot exited with an error.
    pause
)
