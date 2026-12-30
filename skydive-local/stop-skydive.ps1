$ErrorActionPreference = "Stop"
$ComposeDirWsl = "/mnt/c/Users/VICTUS/.gemini/antigravity/scratch/skydive-local"

Write-Host "Stopping Skydive containers (data volumes are preserved)..."
wsl -d Ubuntu -u root -- bash -c "cd '$ComposeDirWsl' && docker compose down && /usr/local/bin/skydive-keepalive --stop"
Write-Host "Skydive stopped."
