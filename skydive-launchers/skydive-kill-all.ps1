$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "Skydive - Kill All Servers"

Write-Host "=== Stopping & Killing All Skydive / Freefall Servers ===" -ForegroundColor Yellow

# 1. Stop Voice Companion + STT server
& powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\stop-agent.ps1"

# 2. Stop any running Freefall CLI processes
Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -match "freefall" -and $_.Name -match "python|freefall"
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped Freefall PID $($_.ProcessId)"
}

# 3. Disable auto-start if present
& powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-voice-agent\disable-autostart.ps1"

# 4. Stop WSL/Docker Skydive containers only if Ubuntu distro is actually running (avoids cold-booting WSL)
$runningDistros = (wsl -l --running 2>$null | Out-String)
if ($runningDistros -match "Ubuntu") {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "C:\Users\VICTUS\.gemini\antigravity\scratch\skydive-local\stop-skydive.ps1"
} else {
    Write-Host "WSL Ubuntu not running (Network UI :8082 already stopped)."
}
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "skydive-keepalive" } | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
}

# 5. Stop Ollama & llama-server to release GPU VRAM
Get-Process -Name "ollama*","llama-server*" -ErrorAction SilentlyContinue | ForEach-Object {
    Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped server: $($_.ProcessName) ($($_.Id))"
}

Write-Host "`n=== Verification ===" -ForegroundColor Green
foreach ($p in @(8178, 8787, 8082, 11434)) {
    $up = $false
    try {
        $c = New-Object System.Net.Sockets.TcpClient
        $c.Connect("127.0.0.1", $p)
        $up = $true
        $c.Close()
    } catch {}
    Write-Host ("  Port {0} active: {1}" -f $p, $up)
}
Read-Host "`nAll Skydive/Freefall servers stopped. Press Enter to close"
