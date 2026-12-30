param([int]$Port = $(if ($env:BACKEND_PORT) { [int]$env:BACKEND_PORT } else { 18000 }))
$pidFile = Join-Path (Get-Location) "runtime/api/api-$Port.pid"
if (-not (Test-Path -LiteralPath $pidFile)) { Write-Output "no pid file for port $Port"; exit 0 }
$id = [int](Get-Content -LiteralPath $pidFile -Raw).Trim()
$process = Get-Process -Id $id -ErrorAction SilentlyContinue
if ($process) { Stop-Process -Id $id -Force; Write-Output "stopped api pid=$id" } else { Write-Output "api pid=$id is not running" }
Remove-Item -LiteralPath $pidFile -Force
