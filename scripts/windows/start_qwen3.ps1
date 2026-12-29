param(
  [string]$ModelPath = $env:MODEL_PATH,
  [int]$Port = $(if ($env:MODEL_PORT) { [int]$env:MODEL_PORT } else { 8001 })
)
$ErrorActionPreference = "Stop"
if (-not $ModelPath) { $ModelPath = "models/modelscope/models/Qwen--Qwen3-0.6B/snapshots/master" }
if (-not (Get-Command vllm -ErrorAction SilentlyContinue)) {
  throw "vLLM is not installed in the active environment. Use scripts/serve_qwen3_vllm.sh on a Linux CUDA host or install a supported Windows build."
}
if (-not (Test-Path -LiteralPath $ModelPath)) { throw "Model path does not exist: $ModelPath" }
$logDir = Join-Path (Get-Location) "runtime/model"
New-Item -ItemType Directory -Force $logDir | Out-Null
$stdout = Join-Path $logDir "vllm-$Port.stdout.log"
$stderr = Join-Path $logDir "vllm-$Port.stderr.log"
$args = @("serve", $ModelPath, "--host", "127.0.0.1", "--port", "$Port", "--dtype", "auto", "--max-model-len", "8192", "--gpu-memory-utilization", "0.80")
$process = Start-Process -FilePath "vllm" -ArgumentList $args -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
Set-Content -LiteralPath (Join-Path $logDir "vllm-$Port.pid") -Value $process.Id
Write-Output "started pid=$($process.Id) port=$Port stdout=$stdout stderr=$stderr"
