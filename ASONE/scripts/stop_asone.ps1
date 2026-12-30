$ErrorActionPreference = "SilentlyContinue"
Write-Host "[ASONE] Terminating ASONE services..." -ForegroundColor Yellow

try {
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:7860/api/shutdown" -TimeoutSec 2 | Out-Null
} catch {}

$targets = Get-CimInstance Win32_Process | Where-Object {
    ($_.CommandLine -match "asone\.hud" -or
     $_.CommandLine -match "asone\.web" -or
     $_.CommandLine -match "asone\.cli" -or
     $_.CommandLine -match "omnivoice_worker\.py")
}
foreach ($proc in $targets) {
    Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
}

Get-Process -Name "ollama" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
Get-Process -Name "ollama app" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

Write-Host "[ASONE] Terminated cleanly and GPU VRAM freed." -ForegroundColor Green
Start-Sleep -Seconds 1
