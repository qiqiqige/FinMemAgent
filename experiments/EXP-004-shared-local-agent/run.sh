#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python scripts/check_runtime.py --require-gpu
echo "GPU runtime is ready. Start scripts/serve_qwen3_vllm.sh and then the FastAPI service."
