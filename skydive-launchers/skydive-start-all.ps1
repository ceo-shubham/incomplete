$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Skydive - Start All Servers"

function Test-HttpOk([string]$Url) {
    try {
        $r = Invoke-WebRequest -Uri $Url -TimeoutSec 2 -UseBasicParsing
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

Write-Host "=== Starting All Skydive Servers ===" -ForegroundColor Cyan

# 1. Start Skydive Voice Agent + Whisper STT (:8178) + Dashboard (:8787)
Write-Host "[1/2] Starting Skydive Voice Agent, Whisper STT (:8178), Dashboard (:8787)..."
if (-not (Test-HttpOk "http://127.0.0.1:8787/api/state")) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\start-agent.ps1"
} else {
    Write-Host "Skydive Voice Agent already running."
}

# 2. Start Skydive Network Topology Analyzer (:8082) + WSL2 keepalive
Write-Host "[2/2] Starting Skydive Network Topology Analyzer (:8082)..."
if (-not (Test-HttpOk "http://127.0.0.1:8082/api/status")) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-local\start-skydive.ps1" -NoBrowser
} else {
    Write-Host "Skydive Network UI (:8082) already running."
}

# Wait briefly for Voice Dashboard & STT to finish booting
$dl = (Get-Date).AddSeconds(25)
while ((Get-Date) -lt $dl) {
    if ((Test-HttpOk "http://127.0.0.1:8787/api/state") -and (Test-HttpOk "http://127.0.0.1:8178/health")) { break }
    Start-Sleep -Milliseconds 400
}

Write-Host "`n=== Server Status ===" -ForegroundColor Green
Write-Host ("  Whisper STT (:8178)    : {0}" -f (Test-HttpOk "http://127.0.0.1:8178/health"))
Write-Host ("  Voice Dashboard (:8787): {0}" -f (Test-HttpOk "http://127.0.0.1:8787/api/state"))
Write-Host ("  Network UI (:8082)     : {0}" -f (Test-HttpOk "http://127.0.0.1:8082/api/status"))

if (Test-HttpOk "http://127.0.0.1:8787/api/state") {
    Start-Process "http://127.0.0.1:8787"
}
Read-Host "`nPress Enter to close this launcher window (servers keep running in background)"
