param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$ComposeDirWsl = "/mnt/c/Users/VICTUS/.gemini/antigravity/scratch/skydive-local"

Write-Host "[1/4] Ensuring WSL2 Ubuntu keepalive is running..."
$keepaliveRunning = (wsl -d Ubuntu -u root -- /usr/local/bin/skydive-keepalive --is-running).Trim()
if ($keepaliveRunning -ne "YES") {
    Start-Process -FilePath "wsl.exe" -ArgumentList @("-d", "Ubuntu", "-u", "root", "--", "/usr/local/bin/skydive-keepalive") -WindowStyle Hidden
    for ($k = 0; $k -lt 15; $k++) {
        Start-Sleep -Seconds 1
        $chk = (wsl -d Ubuntu -u root -- /usr/local/bin/skydive-keepalive --is-running).Trim()
        if ($chk -eq "YES") { break }
    }
}

Write-Host "[2/4] Preparing host directories and starting Docker Compose stack..."
wsl -d Ubuntu -u root -- bash -c "mkdir -p /var/run/netns && cd '$ComposeDirWsl' && docker compose up -d"
if ($LASTEXITCODE -ne 0) {
    throw "Failed to start Skydive Docker Compose stack."
}

Write-Host "[3/4] Waiting for Skydive Analyzer & Agent to connect..."
$ready = $false
for ($i = 0; $i -lt 45; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri "http://localhost:8082/api/status" -TimeoutSec 3
        if ($resp.Agents -and ($resp.Agents.PSObject.Properties.Name.Count -gt 0)) {
            $ready = $true
            break
        }
    } catch {
        # Still starting up
    }
    Start-Sleep -Seconds 2
}

if (-not $ready) {
    throw "Timed out waiting for Skydive Analyzer and Agent at http://localhost:8082/api/status"
}

Write-Host "[4/4] Skydive is UP and connected!"
Write-Host "      Web UI : http://localhost:8082"
Write-Host "      ES API : http://localhost:9200"

if (-not $NoBrowser) {
    Start-Process "http://localhost:8082"
}
