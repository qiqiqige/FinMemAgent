# EXP-005 Transformers tool-policy tuning

This experiment tunes a small policy for Agent actions. It does not train the final financial answer model.

## Scope

- SFT warm-up for action selection
- DPO for chosen versus rejected tool trajectories
- GRPO entry point with a rule-based reward gate
- PEFT LoRA adapters on the local Qwen3-0.6B Transformers model

Actions are limited to retrieval, parent backfill, table expansion, calculation, citation verification, clarification, and stop. The policy never bypasses the evidence quality gate.

## Data policy

The sample JSONL is synthetic smoke data. DeepSeek weak labels are not treated as training gold. Real training requires reviewed trajectories with `source`, `confidence`, `is_training_gold`, and `eligibility` fields.

## Run

```powershell
$py = "$env:CONDA_PREFIX\python.exe"
& $py -m pip install -r requirements-rl.txt
& $py scripts/train_tool_policy_lora.py --mode dry-run --data experiments/EXP-005-transformers-tool-policy/data/tool_policy.sample.jsonl --output experiments/EXP-005-transformers-tool-policy/results/dry-run.json
& $py scripts/train_tool_policy_lora.py --mode sft --model models/modelscope/Qwen/Qwen3-0___6B --data experiments/EXP-005-transformers-tool-policy/data/tool_policy.sample.jsonl --output experiments/EXP-005-transformers-tool-policy/checkpoints/sft-smoke --max-steps 1
```

The one-step run is a pipeline smoke test. It is not a quality claim.

The observed smoke result is recorded in `results/sft-smoke-2026-12-30.json`. The generated adapter and tokenizer files remain under the ignored `checkpoints/` directory and must be stored in an artifact registry for a real experiment.
