param([string]$BaseUrl = $(if ($env:MODEL_BASE_URL) { $env:MODEL_BASE_URL } else { "http://localhost:18001/v1" }))
$ErrorActionPreference = "Stop"
try {
  $response = Invoke-RestMethod -Uri ($BaseUrl.TrimEnd('/') + "/models") -Method Get -TimeoutSec 5
  $response | ConvertTo-Json -Depth 8
} catch {
  Write-Error "model endpoint unavailable at $BaseUrl. Check ENABLE_MODEL_CALLS, start script, port, and vLLM log. $($_.Exception.Message)"
  exit 2
}
