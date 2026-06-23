from __future__ import annotations

"""Submission writer — produces answer.csv and evidence.json."""

import csv
import json
from pathlib import Path
from typing import Any


def write_answer_csv(
    results: list[dict[str, Any]],
    output_path: str | Path,
    total_prompt_tokens: int = 0,
    total_completion_tokens: int = 0,
) -> None:
    """Write answer.csv in competition format.

    First row is the summary row, followed by one row per question.
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    total_tokens = total_prompt_tokens + total_completion_tokens

    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["qid", "answer", "prompt_tokens", "completion_tokens", "total_tokens"])

        # Summary row
        writer.writerow(["summary", "", total_prompt_tokens, total_completion_tokens, total_tokens])

        # Question rows
        for r in results:
            writer.writerow([
                r.get("qid", ""),
                r.get("answer", ""),
                r.get("prompt_tokens", 0),
                r.get("completion_tokens", 0),
                r.get("total_tokens", r.get("prompt_tokens", 0) + r.get("completion_tokens", 0)),
            ])


def write_evidence_json(
    results: list[dict[str, Any]],
    output_path: str | Path,
) -> None:
    """Write evidence.json with per-question evidence tracking."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    evidence_data: dict[str, Any] = {}
    for r in results:
        qid = r.get("qid", "")
        evidence_data[qid] = {
            "qid": qid,
            "answer": r.get("answer", ""),
            "mode": r.get("mode", "unknown"),
            "evidence_ids": r.get("evidence_ids", []),
            "judgments": r.get("judgments", []),
        }

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(evidence_data, f, ensure_ascii=False, indent=2)


def _validate_rows(results: list[dict[str, Any]]) -> list[str]:
    """Validate answer rows for common issues. Returns list of warnings."""
    warnings: list[str] = []
    for r in results:
        qid = r.get("qid", "?")
        answer = r.get("answer", "")
        if not answer:
            warnings.append(f"{qid}: empty answer")
        if answer and not all(c in "ABCD" for c in answer):
            warnings.append(f"{qid}: invalid characters in answer '{answer}'")
    return warnings
