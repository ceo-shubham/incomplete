$ErrorActionPreference = "Stop"
$StartupDir = [Environment]::GetFolderPath("Startup")
$VbsPath = Join-Path $StartupDir "Skydive-Voice-Agent.vbs"
if (Test-Path $VbsPath) {
    Remove-Item $VbsPath -Force
    Write-Host "Removed auto-start entry: $VbsPath"
} else {
    Write-Host "Auto-start entry not present."
}
