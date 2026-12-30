param([int]$Port = $(if ($env:MODEL_PORT) { [int]$env:MODEL_PORT } else { 18001 }))
$base = "http://localhost:$Port"
$health = Invoke-RestMethod -Uri ($base + "/health") -Method Get -TimeoutSec 10
$health | ConvertTo-Json -Depth 8
if ($health.status -eq "not_loaded") { Write-Error "Transformers server is reachable but model is not loaded: $($health.error)"; exit 2 }
