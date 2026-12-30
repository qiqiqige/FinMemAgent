param(
  [int]$BackendPort = $(if ($env:BACKEND_PORT) { [int]$env:BACKEND_PORT } else { 18000 })
)
$ErrorActionPreference = "Stop"
$docker = (Get-Command docker -ErrorAction SilentlyContinue).Source
if (-not $docker) { $docker = "C:\Program Files\Docker\Docker\resources\bin\docker.exe" }
if (-not (Test-Path -LiteralPath $docker)) { throw "Docker CLI not found" }
& $docker compose ps
if ($LASTEXITCODE -ne 0) { throw "docker compose ps failed" }
$checks = @{
  backend = "http://localhost:$BackendPort/health"
  phoenix = "http://localhost:6006/"
  qdrant = "http://localhost:6333/healthz"
}
foreach ($item in $checks.GetEnumerator()) {
  $response = Invoke-WebRequest -UseBasicParsing -Uri $item.Value -TimeoutSec 10
  Write-Output "$($item.Key) HTTP $($response.StatusCode)"
}
$redis = & $docker compose exec -T redis redis-cli ping
Write-Output "redis $redis"
$postgres = & $docker compose exec -T postgres pg_isready -U fingraph -d fingraph
Write-Output "postgres $postgres"
