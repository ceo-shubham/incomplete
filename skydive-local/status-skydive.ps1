$ErrorActionPreference = "Continue"
$ComposeDirWsl = "/mnt/c/Users/VICTUS/.gemini/antigravity/scratch/skydive-local"

Write-Host "=== WSL2 Keepalive ==="
wsl -d Ubuntu -u root -- /usr/local/bin/skydive-keepalive --status

Write-Host "`n=== Containers ==="
wsl -d Ubuntu -u root -- bash -c "cd '$ComposeDirWsl' && docker compose ps"

Write-Host "`n=== Skydive API ==="
try {
    $status = Invoke-RestMethod -Uri "http://localhost:8082/api/status" -TimeoutSec 3
    $agents = $status.Agents.PSObject.Properties.Name -join ", "
    Write-Host "Analyzer OK | Connected Agents: $agents"
    $nodes = Invoke-RestMethod -Uri "http://localhost:8082/api/topology" -Method Post -ContentType "application/json" -Body '{"GremlinQuery":"G.V().Count()"}' -TimeoutSec 3
    $flows = Invoke-RestMethod -Uri "http://localhost:8082/api/topology" -Method Post -ContentType "application/json" -Body '{"GremlinQuery":"G.V().Flows().Count()"}' -TimeoutSec 3
    Write-Host "Topology Nodes: $nodes | Active Flows: $flows"
} catch {
    Write-Host "Skydive API unreachable at http://localhost:8082 ($($_.Exception.Message))"
}

Write-Host "`n=== Elasticsearch ==="
try {
    $es = Invoke-RestMethod -Uri "http://localhost:9200/_cluster/health" -TimeoutSec 3
    Write-Host "Cluster: $($es.cluster_name) | Status: $($es.status) | Shards: $($es.active_shards)"
} catch {
    Write-Host "Elasticsearch unreachable at http://localhost:9200 ($($_.Exception.Message))"
}
