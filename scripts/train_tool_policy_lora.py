from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.rl.reward import compute_reward


def load_records(path: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows:
        raise ValueError(f"no records found in {path}")
    for row in rows:
        for key in ("prompt", "chosen", "rejected"):
            if not str(row.get(key, "")).strip():
                raise ValueError(f"record {row.get('id')} is missing {key}")
        if row.get("is_training_gold", False):
            raise ValueError("weak or synthetic records cannot be marked is_training_gold")
    return rows


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    rewards = [compute_reward(**row.get("reward_features", {})) for row in rows]
    return {
        "records": len(rows),
        "sources": sorted({row.get("source", "unknown") for row in rows}),
        "eligible_records": sum(row.get("eligibility") == "preference_candidate" for row in rows),
        "mean_rule_reward": round(sum(rewards) / len(rewards), 6),
        "min_rule_reward": min(rewards),
        "max_rule_reward": max(rewards),
        "training_gold_records": sum(bool(row.get("is_training_gold")) for row in rows),
    }


def run_sft(args: argparse.Namespace, rows: list[dict[str, Any]]) -> None:
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    model = AutoModelForCausalLM.from_pretrained(args.model, trust_remote_code=True)
    dataset = Dataset.from_list([{"text": f"State: {row['prompt']}\nAction: {row['chosen']}"} for row in rows])
    lora = LoraConfig(
        r=8,
        lora_alpha=16,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    )
    config = SFTConfig(
        output_dir=str(args.output),
        max_steps=args.max_steps,
        per_device_train_batch_size=1,
        gradient_accumulation_steps=1,
        learning_rate=1e-4,
        logging_steps=1,
        save_strategy="no",
        report_to=[],
        dataset_text_field="text",
        max_seq_length=args.max_seq_length,
        fp16=False,
    )
    trainer = SFTTrainer(model=model, args=config, train_dataset=dataset, processing_class=tokenizer, peft_config=lora)
    trainer.train()
    trainer.save_model(str(args.output))
    (args.output / "training_summary.json").write_text(
        json.dumps({"mode": "sft", **summarize(rows), "max_steps": args.max_steps}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Train or validate a Transformers LoRA tool policy")
    parser.add_argument("--mode", choices=["dry-run", "sft"], default="dry-run")
    parser.add_argument("--model", default="models/modelscope/Qwen/Qwen3-0___6B")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-steps", type=int, default=1)
    parser.add_argument("--max-seq-length", type=int, default=512)
    args = parser.parse_args()
    rows = load_records(args.data)
    if args.mode == "dry-run":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        summary = {"mode": args.mode, **summarize(rows)}
        args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False))
        return
    args.output.mkdir(parents=True, exist_ok=True)
    run_sft(args, rows)
    print(json.dumps({"mode": args.mode, **summarize(rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
