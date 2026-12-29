#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
python scripts/run_finmemagent_audit.py \
  --query "比较两份年报的结论" \
  --token-budget 1200 \
  --output experiments/EXP-003-finmemagent-audit/results-2026-12-28.json
