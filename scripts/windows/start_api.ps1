param([int]$Port = $(if ($env:BACKEND_PORT) { [int]$env:BACKEND_PORT } else { 18000 }))
$ErrorActionPreference = "Stop"
$root = (Get-Location).Path
$logDir = Join-Path $root "runtime/api"
New-Item -ItemType Directory -Force $logDir | Out-Null
$stdout = Join-Path $logDir "stdout.log"
$stderr = Join-Path $logDir "stderr.log"
$process = Start-Process -FilePath "conda" -ArgumentList @("run", "-n", "pytorch", "python", "-m", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "$Port") -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
Set-Content -LiteralPath (Join-Path $logDir "api-$Port.pid") -Value $process.Id
Write-Output "started api pid=$($process.Id) url=http://localhost:$Port log=$logDir"
