#!/usr/bin/env bash
set -euo pipefail

python scripts/run_evaluation.py \
  --input experiments/EXP-006-evaluation-loop/data/smoke_records.jsonl \
  --dataset-version exp006-smoke-v1 \
  --output experiments/EXP-006-evaluation-loop/results/smoke-report.json
