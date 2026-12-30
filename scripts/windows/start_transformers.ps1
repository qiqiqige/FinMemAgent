param([int]$Port = $(if ($env:MODEL_PORT) { [int]$env:MODEL_PORT } else { 18001 }))
$ErrorActionPreference = "Stop"
$modelPath = if ($env:MODEL_PATH) { $env:MODEL_PATH } else { "models/modelscope/Qwen/Qwen3-0___6B" }
if (-not (Test-Path -LiteralPath $modelPath)) { throw "MODEL_PATH does not exist: $modelPath. Run scripts/download_modelscope.py first." }
$logDir = Join-Path (Get-Location) "runtime/model"
New-Item -ItemType Directory -Force $logDir | Out-Null
$stdout = Join-Path $logDir "transformers-$Port.stdout.log"
$stderr = Join-Path $logDir "transformers-$Port.stderr.log"
$env:MODEL_PATH = $modelPath
$env:MODEL_PORT = "$Port"
$process = Start-Process -FilePath "conda" -ArgumentList @("run", "-n", "pytorch", "python", "scripts/serve_qwen3_transformers.py") -WorkingDirectory (Get-Location) -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
Set-Content -LiteralPath (Join-Path $logDir "transformers-$Port.pid") -Value $process.Id
Write-Output "started Transformers model server pid=$($process.Id) port=$Port log=$logDir"
