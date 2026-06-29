"""06 — V19 Multi-Dimension Fusion: weighted-vote merge of three experiment outputs.

Reads answer_results.jsonl from three V19 experiments, computes per-format
accuracy weights from their gold comparison reports, and produces a fused
answer set via weighted voting.

Usage: python scripts/06_fuse_v19.py [--output-dir PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.data.questions import load_questions
from agent.config import Settings
from agent.io.jsonl import read_jsonl, write_jsonl


EXPERIMENT_DIRS = {
    "V19-A": ROOT / "outputs" / "experiments" / "v19-evidence-deep",
    "V19-B": ROOT / "outputs" / "experiments" / "v19-cross-verify-v2",
    "V19-C": ROOT / "outputs" / "experiments" / "v19-domain-tuned",
}

def _find_latest_results(base_dir: Path) -> Path | None:
    """Find the latest answer_results.jsonl in a timestamped experiment directory."""
    candidates = sorted(base_dir.glob("*/answer_results.jsonl"))
    return candidates[-1] if candidates else None

_v18_candidates = sorted((ROOT / "outputs" / "experiments" / "v18").glob("*/answer_results.jsonl"))
V18_PATH = _v18_candidates[-1] if _v18_candidates else ROOT / "outputs" / "experiments" / "v18" / "answer_results.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V19 multi-experiment weighted-vote fusion")
    parser.add_argument("--output-dir", type=Path,
                        default=ROOT / "outputs" / "experiments" / "v19-fused")
    parser.add_argument("--v18-results", type=Path, default=V18_PATH)
    parser.add_argument("--gold", type=Path,
                        default=ROOT / "devsets" / "answer_v3.jsonl")
    args = parser.parse_args()

    # ---- 1. Load experiment results ----
    print("=" * 60)
    print("  V19 Multi-Dimension Fusion")
    print("=" * 60)

    exp_answers: dict[str, dict[str, str]] = {}
    exp_reports: dict[str, dict] = {}

    for exp_name, exp_dir in EXPERIMENT_DIRS.items():
        results_path = _find_latest_results(exp_dir)
        if results_path is None:
            print(f"\n[WARN] {exp_name}: no results found in {exp_dir}")
            print(f"   Run: python scripts/04_run_experiment.py --experiment "
                  f"{exp_name.replace('-', '_').replace('V19-', 'v19-').lower()}")
            sys.exit(1)
        report_path = results_path.parent / "gold_vs_experiment_report.json"

        exp_answers[exp_name] = {
            r["qid"]: r.get("answer", "") for r in read_jsonl(results_path)
        }
        if report_path.exists():
            with open(report_path, encoding="utf-8") as f:
                exp_reports[exp_name] = json.load(f)

        print(f"\n{exp_name}: {len(exp_answers[exp_name])} answers loaded")

    # ---- 2. Load V18 results (fallback) ----
    v18_answers: dict[str, str] = {}
    if args.v18_results.exists():
        v18_answers = {
            r["qid"]: r.get("answer", "") for r in read_jsonl(args.v18_results)
        }
    print(f"V18 (fallback): {len(v18_answers)} answers loaded")

    # ---- 3. Load question metadata ----
    settings = Settings.from_env()
    questions = load_questions(settings.questions_root)
    qinfo = {q.qid: q for q in questions if q.split == "A"}

    # ---- 4. Compute per-format weights from gold reports ----
    # Default weights if no gold report available
    DEFAULT_WEIGHTS = {"mcq": 0.85, "multi": 0.80, "tf": 0.90}

    accuracy_by_exp_and_format: dict[str, dict[str, float]] = {}
    for exp_name in EXPERIMENT_DIRS:
        report = exp_reports.get(exp_name, {})
        by_format = report.get("by_format", {})
        fmt_weights: dict[str, float] = {}
        for fmt in ["mcq", "multi", "tf"]:
            fmt_stats = by_format.get(fmt, {})
            match = fmt_stats.get("match", 0)
            total = fmt_stats.get("total", 0)
            fmt_weights[fmt] = (match / total) if total > 0 else DEFAULT_WEIGHTS[fmt]
        accuracy_by_exp_and_format[exp_name] = fmt_weights

    print("\n--- Per-Format Accuracy Weights ---")
    for exp_name, fmt_weights in accuracy_by_exp_and_format.items():
        print(f"  {exp_name}: mcq={fmt_weights['mcq']:.3f} "
              f"multi={fmt_weights['multi']:.3f} tf={fmt_weights['tf']:.3f}")

    # ---- 5. Weighted voting ----
    all_qids = set()
    for answers in exp_answers.values():
        all_qids.update(answers.keys())

    fused_answers: dict[str, str] = {}
    vote_stats: dict[str, int] = defaultdict(int)  # agreement level stats

    for qid in sorted(all_qids):
        info = qinfo.get(qid)
        fmt = info.answer_format if info else "multi"

        # Collect votes with weights
        votes: Counter = Counter()
        for exp_name in EXPERIMENT_DIRS:
            answer = exp_answers[exp_name].get(qid, "")
            if answer:
                weight = accuracy_by_exp_and_format[exp_name].get(fmt, 0.8)
                votes[answer] += weight

        if not votes:
            # No experiment has an answer → fallback to V18
            fused_answers[qid] = v18_answers.get(qid, "A")
            continue

        total_weight = sum(votes.values())
        top_answer, top_votes = votes.most_common(1)[0]

        # Safety: if top answer has < 60% of total weight → disagreement → fallback V18
        if top_votes / total_weight < 0.6:
            fused_answers[qid] = v18_answers.get(qid, top_answer)
            vote_stats["fallback_to_v18"] += 1
        else:
            fused_answers[qid] = top_answer

        # Count agreement level
        unique_answers = len(set(
            exp_answers[exp].get(qid, "") for exp in EXPERIMENT_DIRS
        ))
        if unique_answers == 1:
            vote_stats["all_agree"] += 1
        elif unique_answers == 2:
            vote_stats["two_agree"] += 1
        else:
            vote_stats["all_disagree"] += 1

    print(f"\n--- Vote Agreement Stats ---")
    for level, count in sorted(vote_stats.items()):
        print(f"  {level}: {count}")

    # ---- 6. Write fused output ----
    args.output_dir.mkdir(parents=True, exist_ok=True)

    fused_records = []
    for qid, answer in sorted(fused_answers.items()):
        fused_records.append({
            "qid": qid,
            "answer": answer,
            "strategy": "v19_fused_weighted_vote",
            "individual_answers": {
                exp: exp_answers[exp].get(qid, "")
                for exp in EXPERIMENT_DIRS
            },
        })

    output_path = args.output_dir / "answer_results.jsonl"
    write_jsonl(output_path, fused_records)
    print(f"\nFused results written to {output_path}")
    print(f"Total: {len(fused_records)} answers")

    # ---- 7. Compare vs gold if available ----
    if args.gold.exists():
        gold_map = _load_gold(args.gold)
        match = 0
        diff = 0
        by_domain = defaultdict(lambda: {"match": 0, "total": 0})
        by_format = defaultdict(lambda: {"match": 0, "total": 0})

        for qid, answer in fused_answers.items():
            gold_answer = gold_map.get(qid, "")
            info = qinfo.get(qid)
            domain = info.domain if info else "?"
            fmt = info.answer_format if info else "?"

            by_domain[domain]["total"] += 1
            by_format[fmt]["total"] += 1

            if answer == gold_answer:
                match += 1
                by_domain[domain]["match"] += 1
                by_format[fmt]["match"] += 1
            else:
                diff += 1

        total = match + diff
        accuracy = match / total * 100 if total else 0

        print(f"\n{'='*60}")
        print(f"  Fused vs Gold: {match}/{total} ({accuracy:.1f}%)")
        print(f"{'='*60}")

        print("\n--- By Domain ---")
        for domain in ["financial_reports", "financial_contracts",
                        "insurance", "regulatory", "research"]:
            stats = by_domain[domain]
            acc = stats["match"] / stats["total"] * 100 if stats["total"] else 0
            print(f"  {domain:25s} {stats['match']:2d}/{stats['total']:2d}  {acc:5.1f}%")

        print("\n--- By Format ---")
        for fmt in ["mcq", "multi", "tf"]:
            stats = by_format[fmt]
            acc = stats["match"] / stats["total"] * 100 if stats["total"] else 0
            print(f"  {fmt:10s} {stats['match']:2d}/{stats['total']:2d}  {acc:5.1f}%")

        # Write gold comparison report
        report = {
            "gold_file": str(args.gold),
            "fused_file": str(output_path),
            "matched": match,
            "diff": diff,
            "total": total,
            "accuracy": round(accuracy, 2),
            "by_domain": {
                d: {"match": s["match"], "total": s["total"],
                    "accuracy": round(s["match"] / s["total"] * 100, 1)
                    if s["total"] else 0}
                for d, s in sorted(by_domain.items())
            },
            "by_format": {
                f: {"match": s["match"], "total": s["total"],
                    "accuracy": round(s["match"] / s["total"] * 100, 1)
                    if s["total"] else 0}
                for f, s in sorted(by_format.items())
            },
            "vote_stats": dict(vote_stats),
        }
        report_path = args.output_dir / "gold_vs_experiment_report.json"
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"\nGold comparison report: {report_path}")


def _load_gold(path: Path) -> dict[str, str]:
    """Load gold answers from JSONL file."""
    gold: dict[str, str] = {}
    for row in read_jsonl(path):
        qid = row.get("qid", "")
        answer = row.get("final_answer", "") or row.get("answer", "")
        if qid and answer:
            gold[qid] = "".join(sorted(c for c in answer.upper() if c in "ABCD"))
    return gold


if __name__ == "__main__":
    main()
