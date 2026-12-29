param([string]$BaseUrl = "http://localhost:8000")
$ErrorActionPreference = "Stop"
$health = Invoke-RestMethod -Uri ($BaseUrl.TrimEnd('/') + "/health") -Method Get -TimeoutSec 5
$health | ConvertTo-Json -Depth 8
$model = Invoke-RestMethod -Uri ($BaseUrl.TrimEnd('/') + "/v1/model/health") -Method Get -TimeoutSec 5
$model | ConvertTo-Json -Depth 8
