$ErrorActionPreference = "Continue"
Get-CimInstance Win32_Process | Where-Object {
    $_.CommandLine -match "skydive_companion\.py|stt_server\.py"
} | ForEach-Object {
    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped PID $($_.ProcessId)"
}
Write-Host "Skydive Voice Agent stopped."
