param(
  [int]$Port = $(if ($env:MODEL_PORT) { [int]$env:MODEL_PORT } else { 18001 }),
  [string]$ModelPath = $(if ($env:MODEL_PATH) { $env:MODEL_PATH } else { "models/modelscope/Qwen/Qwen3-0___6B" }),
  [string]$Image = "vllm/vllm-openai:latest"
)
$ErrorActionPreference = "Stop"
$docker = (Get-Command docker -ErrorAction SilentlyContinue).Source
if (-not $docker) { $docker = "C:\Program Files\Docker\Docker\resources\bin\docker.exe" }
if (-not (Test-Path -LiteralPath $docker)) { throw "Docker CLI not found. Start Docker Desktop with WSL2 integration first." }
$resolved = (Resolve-Path -LiteralPath $ModelPath -ErrorAction Stop).Path
Write-Output "Starting $Image with model $resolved on port $Port"
& $docker run --rm --name fingraph-vllm --gpus all -p "${Port}:8000" -v "${resolved}:/models/Qwen/Qwen3-0___6B:ro" $Image `
  --model /models/Qwen/Qwen3-0___6B --host 0.0.0.0 --port 8000 --dtype auto `
  --max-model-len 4096 --gpu-memory-utilization 0.70 --trust-remote-code
