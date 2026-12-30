param([int]$Port = $(if ($env:MODEL_PORT) { [int]$env:MODEL_PORT } else { 18001 }))
$pidFile = Join-Path (Get-Location) "runtime/model/transformers-$Port.pid"
if (-not (Test-Path -LiteralPath $pidFile)) { Write-Output "no pid file for port $Port"; exit 0 }
$id = [int](Get-Content -LiteralPath $pidFile -Raw).Trim()
$process = Get-Process -Id $id -ErrorAction SilentlyContinue
if ($process) { Stop-Process -Id $id -Force; Write-Output "stopped Transformers server pid=$id" } else { Write-Output "pid=$id is not running" }
Remove-Item -LiteralPath $pidFile -Force
