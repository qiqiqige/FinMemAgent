"""Score answer_results.jsonl against answer_v3.jsonl gold standard."""
from __future__ import annotations

import argparse, json, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def parse_answer_v3(path: Path) -> dict[str, str]:
    """Parse pretty-printed JSON objects from answer_v3.jsonl."""
    raw = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    results = {}
    pos = 0
    raw_stripped = raw.strip()
    while pos < len(raw_stripped):
        while pos < len(raw_stripped) and raw_stripped[pos] in " \t\n\r":
            pos += 1
        if pos >= len(raw_stripped):
            break
        try:
            obj, end = decoder.raw_decode(raw_stripped, pos)
            qid = obj.get("qid", "")
            answer = str(obj.get("final_answer", "")).strip().upper()
            answer = "".join(sorted(set(answer)))
            if qid and answer:
                results[qid] = answer
            pos = end
        except json.JSONDecodeError:
            pos += 1
    return results


def load_results(path: Path) -> dict[str, str]:
    """Load answer from answer_results.jsonl."""
    results = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            row = json.loads(line)
            qid = row.get("qid", "")
            answer = str(row.get("answer", "")).strip().upper()
            answer = "".join(sorted(set(answer)))
            if qid:
                results[qid] = answer
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Score results against gold standard")
    parser.add_argument("--gold", type=Path, default=ROOT / "answer_v3.jsonl")
    parser.add_argument("--results", type=Path, required=True, help="answer_results.jsonl to score")
    parser.add_argument("--output", type=Path, default=None, help="Optional report output path")
    args = parser.parse_args()

    gold = parse_answer_v3(args.gold)
    results = load_results(args.results)

    print(f"Gold answers: {len(gold)}")
    print(f"Result answers: {len(results)}")

    correct = 0
    wrong = 0
    missing = 0
    wrong_details = []
    domain_stats = Counter()
    domain_correct = Counter()

    for qid, gold_answer in sorted(gold.items()):
        result_answer = results.get(qid)
        domain = _guess_domain(qid)
        domain_stats[domain] += 1
        if result_answer is None:
            missing += 1
            wrong_details.append({"qid": qid, "gold": gold_answer, "result": "MISSING", "domain": domain})
        elif result_answer == gold_answer:
            correct += 1
            domain_correct[domain] += 1
        else:
            wrong += 1
            wrong_details.append({"qid": qid, "gold": gold_answer, "result": result_answer, "domain": domain})

    total = len(gold)
    accuracy = correct / total * 100 if total else 0

    # Token estimate from results
    total_tokens = 0
    with open(args.results, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
                usage = row.get("token_usage") or {}
                total_tokens += int(usage.get("total_tokens", 0))
            except Exception:
                pass

    token_score = max(0, min(1, (5_000_000 - total_tokens) / 5_000_000))
    estimated_score = 100 * (accuracy / 100) * (0.7 + 0.3 * token_score)

    print(f"\n{'=' * 60}")
    print(f"SCORING REPORT")
    print(f"{'=' * 60}")
    print(f"Total questions: {total}")
    print(f"Correct: {correct}")
    print(f"Wrong: {wrong}")
    print(f"Missing: {missing}")
    print(f"Accuracy: {accuracy:.1f}% ({correct}/{total})")
    print(f"Total tokens: {total_tokens:,}")
    print(f"Token score: {token_score:.4f}")
    print(f"Estimated official score: {estimated_score:.2f}")
    print(f"\n--- By domain ---")
    for domain in sorted(domain_stats):
        d_correct = domain_correct.get(domain, 0)
        d_total = domain_stats[domain]
        print(f"  {domain}: {d_correct}/{d_total} ({d_correct/d_total*100:.1f}%)")
    print(f"\n--- Wrong answers ---")
    for d in wrong_details:
        print(f"  {d['qid']} [{d['domain']}]: gold={d['gold']}, result={d['result']}")

    if args.output:
        report = {
            "accuracy": accuracy,
            "correct": correct,
            "wrong": wrong,
            "missing": missing,
            "total": total,
            "total_tokens": total_tokens,
            "token_score": token_score,
            "estimated_score": estimated_score,
            "wrong_details": wrong_details,
            "domain_stats": dict(domain_stats),
            "domain_correct": dict(domain_correct),
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nReport saved to {args.output}")


def _guess_domain(qid: str) -> str:
    if qid.startswith("fc_"):
        return "financial_contracts"
    elif qid.startswith("fin_"):
        return "financial_reports"
    elif qid.startswith("ins_"):
        return "insurance"
    elif qid.startswith("reg_"):
        return "regulatory"
    elif qid.startswith("res_"):
        return "research"
    return "unknown"


if __name__ == "__main__":
    main()
