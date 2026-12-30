#!/usr/bin/env bash
set -euo pipefail
python scripts/train_tool_policy_lora.py \
  --mode "${MODE:-dry-run}" \
  --model "${MODEL_PATH:-models/modelscope/Qwen/Qwen3-0___6B}" \
  --data experiments/EXP-005-transformers-tool-policy/data/tool_policy.sample.jsonl \
  --output "${OUTPUT_DIR:-experiments/EXP-005-transformers-tool-policy/checkpoints/smoke}" \
  --max-steps "${MAX_STEPS:-1}"
