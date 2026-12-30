$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Freefall Original - Current Run & Terminal"

$FreefallDir = "C:\Users\VICTUS\.gemini\antigravity\scratch\freefall-original"
$VenvScripts = Join-Path $FreefallDir ".venv\Scripts"
$FreefallExe = Join-Path $VenvScripts "freefall.exe"
$FreefallCfg = Join-Path $FreefallDir "freefall.toml"
$OllamaExe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"

function Test-TcpPort([int]$Port) {
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect("127.0.0.1", $Port)
        $c.Close()
        return $true
    } catch {
        return $false
    }
}

if (-not (Test-TcpPort 11434) -and (Test-Path $OllamaExe)) {
    Write-Host "Starting Ollama server (11434)..."
    Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden
    $dl = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $dl -and -not (Test-TcpPort 11434)) { Start-Sleep -Milliseconds 300 }
}

Write-Host "Warming up freefall-vl on GPU..."
try {
    $warmBody = '{"model":"freefall-vl","stream":false,"keep_alive":-1,"options":{"num_predict":1},"messages":[{"role":"user","content":"ready"}]}'
    Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/chat" -Method Post -ContentType "application/json" -Body $warmBody -TimeoutSec 30 | Out-Null
} catch {}

$env:Path = "$VenvScripts;$env:Path"
Set-Location $FreefallDir

Write-Host "=== Freefall Original Runner (Standalone) ===" -ForegroundColor Cyan
Write-Host "Config: $FreefallCfg" -ForegroundColor DarkGray

while ($true) {
    $task = Read-Host "`nEnter task to run now (Enter = open Freefall shell, Q = quit)"
    if ($task -match "^[qQ]$") { break }
    if ([string]::IsNullOrWhiteSpace($task)) {
        Write-Host "`nInteractive Freefall shell active in $FreefallDir (type 'exit' to close)." -ForegroundColor Green
        & powershell -NoExit -NoProfile
        break
    }
    & $FreefallExe run --config $FreefallCfg --live --yes-live --no-confirm --text $task
}
