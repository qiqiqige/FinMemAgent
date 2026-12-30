$docker = (Get-Command docker -ErrorAction SilentlyContinue).Source
if (-not $docker) { $docker = "C:\Program Files\Docker\Docker\resources\bin\docker.exe" }
if (Test-Path -LiteralPath $docker) { & $docker rm -f fingraph-vllm 2>$null }
