$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Freefall Original - Voice Mode"

$FreefallDir = "C:\Users\VICTUS\.gemini\antigravity\scratch\freefall-original"
$FreefallExe = Join-Path $FreefallDir ".venv\Scripts\freefall.exe"
$FreefallPyW = Join-Path $FreefallDir ".venv\Scripts\pythonw.exe"
$FreefallCfg = Join-Path $FreefallDir "freefall.toml"
$SttScript = Join-Path $FreefallDir "scripts\freefall_stt.py"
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

Write-Host "=== Freefall Original (Standalone Voice Mode) ===" -ForegroundColor Cyan

if (-not (Test-TcpPort 11434) -and (Test-Path $OllamaExe)) {
    Write-Host "Starting Ollama server (11434)..."
    Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden
    $dl = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $dl -and -not (Test-TcpPort 11434)) { Start-Sleep -Milliseconds 300 }
}

if (-not (Test-TcpPort 8178) -and (Test-Path $SttScript) -and (Test-Path $FreefallPyW)) {
    Write-Host "Starting standalone Freefall Hex Parakeet STT server (127.0.0.1:8178)..."
    Start-Process -FilePath $FreefallPyW -ArgumentList @("`"$SttScript`"", "--host", "127.0.0.1", "--port", "8178") -WorkingDirectory $FreefallDir -WindowStyle Hidden
    $dl = (Get-Date).AddSeconds(25)
    while ((Get-Date) -lt $dl) {
        try {
            $r = Invoke-WebRequest -Uri "http://127.0.0.1:8178/health" -TimeoutSec 1 -UseBasicParsing
            if ($r.StatusCode -eq 200) { break }
        } catch {}
        Start-Sleep -Milliseconds 350
    }
}

# Pre-warm freefall-vl into GPU VRAM BEFORE listening so Turn 1 responds fast
Write-Host "Warming up freefall-vl on GPU..."
try {
    $warmBody = '{"model":"freefall-vl","stream":false,"keep_alive":-1,"options":{"num_predict":1},"messages":[{"role":"user","content":"ready"}]}'
    Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/chat" -Method Post -ContentType "application/json" -Body $warmBody -TimeoutSec 30 | Out-Null
} catch {
    Write-Host "Ollama warmup skipped: $_" -ForegroundColor DarkGray
}

Set-Location $FreefallDir
Write-Host "`nVoice hotkey mode active! Hold or tap Right Shift + Right Alt to speak (Esc twice, Ctrl+C, or say 'quit freefall' to stop)." -ForegroundColor Green
& $FreefallExe run --config $FreefallCfg --live --yes-live --no-confirm --voice --loop --ptt-hotkey rshift+ralt
Write-Host "`nFreefall stopped (exit code $LASTEXITCODE)." -ForegroundColor Yellow
Read-Host "Press Enter to close window"
