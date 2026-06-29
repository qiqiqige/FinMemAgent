"""05 — 实验间对比：聚合多个实验 run_metadata.json，生成对比报告。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Compare experiment runs")
    parser.add_argument("--base-dir", type=Path,
                        default=ROOT / "outputs" / "experiments",
                        help="Experiment output root")
    parser.add_argument("--output", type=Path,
                        default=ROOT / "outputs" / "experiments" / "comparison_report",
                        help="Output base name (without extension)")
    args = parser.parse_args()

    # Collect all run_metadata.json files
    runs: list[dict] = []
    for meta_path in sorted(args.base_dir.rglob("run_metadata.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["_path"] = str(meta_path.parent.relative_to(ROOT))
            runs.append(meta)
        except Exception:
            continue

    if not runs:
        print("No experiment runs found.")
        return

    # Build comparison
    comparison = {
        "generated_at": _now_iso(),
        "run_count": len(runs),
        "by_experiment": {},
    }

    for run in runs:
        exp = run.get("experiment", "unknown")
        if exp not in comparison["by_experiment"]:
            comparison["by_experiment"][exp] = []
        comparison["by_experiment"][exp].append({
            "timestamp": run.get("timestamp"),
            "path": run.get("_path"),
            "accuracy": run["results"]["accuracy"],
            "correct": run["results"]["correct"],
            "wrong": run["results"]["wrong"],
            "token_total": run["results"]["token_total"],
            "token_score": run["results"]["token_score"],
            "estimated_final_score": run["results"]["estimated_final_score"],
            "vs_baseline_delta": run["results"]["vs_baseline_delta"],
            "ablation_tags": run.get("ablation_tags", []),
            "wrong_qids": [d["qid"] for d in run.get("wrong_details", [])],
        })

    # Best per experiment
    best = {}
    for exp, entries in comparison["by_experiment"].items():
        best[exp] = max(entries, key=lambda e: e["estimated_final_score"])

    comparison["best_per_experiment"] = best

    # Complementarity analysis
    all_wrong_sets = {
        exp: set(entries[0]["wrong_qids"])
        for exp, entries in comparison["by_experiment"].items()
        if entries
    }
    v14_wrong = {
        "fc_a_002", "fc_a_004", "fc_a_005", "fc_a_007", "fc_a_011",
        "fc_a_012", "fc_a_013", "fc_a_014", "fc_a_015", "fc_a_018",
        "fc_a_019", "fin_a_007", "ins_a_006", "ins_a_011", "ins_a_014",
        "ins_a_016", "ins_a_019", "reg_a_001", "reg_a_003", "reg_a_004",
        "reg_a_005", "reg_a_007", "reg_a_011", "reg_a_017", "res_a_003",
        "res_a_006", "res_a_016", "res_a_017",
    }
    fixed_sets = {exp: v14_wrong - wrong_set for exp, wrong_set in all_wrong_sets.items()}
    new_error_sets = {exp: wrong_set - v14_wrong for exp, wrong_set in all_wrong_sets.items()}

    # Compute pairwise overlap of fixed questions
    exp_names = sorted(fixed_sets.keys())
    pairwise_overlap = {}
    for i, a in enumerate(exp_names):
        for b in exp_names[i + 1:]:
            overlap = fixed_sets[a] & fixed_sets[b]
            pairwise_overlap[f"{a} ∩ {b}"] = {
                "count": len(overlap),
                "qids": sorted(overlap),
            }

    # Union of all fixed
    all_fixed_union = set()
    for s in fixed_sets.values():
        all_fixed_union |= s

    comparison["complementarity"] = {
        "v14_wrong_count": len(v14_wrong),
        "fixed_per_experiment": {exp: sorted(qids) for exp, qids in fixed_sets.items()},
        "new_errors_per_experiment": {exp: sorted(qids) for exp, qids in new_error_sets.items()},
        "pairwise_overlap": pairwise_overlap,
        "all_fixed_union": sorted(all_fixed_union),
        "all_fixed_count": len(all_fixed_union),
        "complementarity_score": round(len(all_fixed_union) / len(v14_wrong), 2) if v14_wrong else 0,
    }

    # Save JSON
    json_path = Path(str(args.output) + ".json")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8")

    # Generate Markdown
    md = _render_comparison_md(comparison, best)
    md_path = Path(str(args.output) + ".md")
    md_path.write_text(md, encoding="utf-8")

    print(f"Comparison report saved to {json_path} and {md_path}")
    print(f"\n{md}")


def _render_comparison_md(comp: dict, best: dict) -> str:
    lines = [
        "# V15 Experiment Comparison Report",
        f"\nGenerated: {comp['generated_at']}",
        f"Total runs analyzed: {comp['run_count']}",
        "",
        "## Best Result Per Experiment",
        "",
        "| Experiment | Accuracy | Correct | Token | Token Score | Final Score | vs V14 |",
        "|------------|----------|---------|-------|-------------|-------------|--------|",
    ]
    for exp, entry in sorted(best.items()):
        lines.append(
            f"| {exp} | {entry['accuracy']:.1f}% | {entry['correct']} | "
            f"{entry['token_total']:,} | {entry['token_score']:.4f} | "
            f"{entry['estimated_final_score']:.2f} | {entry['vs_baseline_delta']:+.2f} |"
        )

    complem = comp.get("complementarity", {})
    lines.extend([
        "",
        "## Complementarity Analysis",
        "",
        f"- V14 wrong questions: {complem.get('v14_wrong_count', 0)}",
        f"- All experiments combined fix: {complem.get('all_fixed_count', 0)} questions",
        f"- Complementarity score: {complem.get('complementarity_score', 0):.2f}",
        "",
        "### Fixed Per Experiment",
    ])
    for exp, qids in sorted(complem.get("fixed_per_experiment", {}).items()):
        lines.append(f"- **{exp}**: {len(qids)} fixed — {', '.join(qids) if qids else 'none'}")

    lines.extend([
        "",
        "### New Errors Per Experiment (regressions)",
    ])
    for exp, qids in sorted(complem.get("new_errors_per_experiment", {}).items()):
        lines.append(f"- **{exp}**: {len(qids)} new — {', '.join(qids) if qids else 'none'}")

    lines.extend([
        "",
        "### Pairwise Overlap of Fixed Questions",
    ])
    for pair, data in sorted(complem.get("pairwise_overlap", {}).items()):
        lines.append(f"- **{pair}**: {data['count']} shared — {', '.join(data['qids']) if data['qids'] else 'none'}")

    return "\n".join(lines)


def _now_iso() -> str:
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone(timedelta(hours=8))).isoformat()


if __name__ == "__main__":
    main()
