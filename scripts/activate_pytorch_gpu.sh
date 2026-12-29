#!/usr/bin/env bash
set -euo pipefail

if ! command -v conda >/dev/null 2>&1; then
  echo "conda was not found. Run this script on the computer that owns the pytorch environment." >&2
  exit 2
fi

CONDA_BASE="$(conda info --base)"
# shellcheck disable=SC1091
source "$CONDA_BASE/etc/profile.d/conda.sh"
conda activate pytorch
python scripts/check_runtime.py --require-gpu
python -m pip install -U vllm transformers modelscope
python scripts/run_qwen3.py --model-path models/modelscope/models/Qwen--Qwen3-0.6B/snapshots/master
