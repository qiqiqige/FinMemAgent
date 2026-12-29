#!/usr/bin/env bash
set -euo pipefail
MODEL_PATH="${1:-models/modelscope/models/Qwen--Qwen3-0.6B/snapshots/master}"
if ! command -v nvidia-smi >/dev/null 2>&1; then
  echo "nvidia-smi not found. Run this script on the GPU host inside conda activate pytorch." >&2
  exit 2
fi
exec vllm serve "$MODEL_PATH" \
  --host 0.0.0.0 \
  --port "${PORT:-8001}" \
  --dtype auto \
  --max-model-len "${MAX_MODEL_LEN:-8192}" \
  --gpu-memory-utilization "${GPU_MEMORY_UTILIZATION:-0.80}"
