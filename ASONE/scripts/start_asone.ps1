$ErrorActionPreference = "SilentlyContinue"
$AsoneRoot = Split-Path -Parent $PSScriptRoot
$VenvPythonW = Join-Path $AsoneRoot ".venv\Scripts\pythonw.exe"
$VenvPython = Join-Path $AsoneRoot ".venv\Scripts\python.exe"
$PyExe = if (Test-Path $VenvPythonW) { $VenvPythonW } else { $VenvPython }
$OllamaExe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
$LogDir = Join-Path $AsoneRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Test-Port($Port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(400, $false)
        if ($ok -and $client.Connected) { $client.EndConnect($iar); $client.Close(); return $true }
        $client.Close()
    } catch {}
    return $false
}

Write-Host "[ASONE] Starting Ollama & Compact Floating HUD..." -ForegroundColor Cyan

if (-not (Test-Port 11434)) {
    if (Test-Path $OllamaExe) {
        Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden
        for ($i = 0; $i -lt 30; $i++) {
            if (Test-Port 11434) { break }
            Start-Sleep -Milliseconds 500
        }
    }
}

$existing = Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "asone\.hud" }
if (-not $existing) {
    $env:PYTHONPATH = Join-Path $AsoneRoot "src"
    Start-Process -FilePath $PyExe `
        -ArgumentList "-m", "asone.hud" `
        -WorkingDirectory $AsoneRoot `
        -WindowStyle Hidden
}

Write-Host "[ASONE] Floating HUD active (Mic ON, Voice ON, Screen Watch ON)." -ForegroundColor Green
Start-Sleep -Seconds 1
