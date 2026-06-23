from __future__ import annotations

"""Gold Standard data loader for evaluation.

Loads manually annotated gold-standard answers, evidence chunks,
and reasoning patterns for benchmark evaluation.
"""

import json
from pathlib import Path
from typing import Any


class GoldStandard:
    """Gold-standard evaluation data.

    Contains manually verified:
    - correct answers
    - relevant evidence chunk IDs
    - expected reasoning patterns
    - answer formats
    """

    def __init__(self):
        self._answers: dict[str, str] = {}          # qid -> gold answer
        self._formats: dict[str, str] = {}           # qid -> answer_format
        self._chunks: dict[str, list[str]] = {}      # qid -> gold chunk IDs
        self._domains: dict[str, str] = {}           # qid -> domain
        self._difficulties: dict[str, str] = {}      # qid -> easy|medium|hard

    def add_question(
        self,
        qid: str,
        gold_answer: str,
        answer_format: str = "mcq",
        gold_chunks: list[str] | None = None,
        domain: str = "",
        difficulty: str = "medium",
    ) -> None:
        """Add a gold-standard question."""
        self._answers[qid] = gold_answer
        self._formats[qid] = answer_format
        if gold_chunks:
            self._chunks[qid] = gold_chunks
        if domain:
            self._domains[qid] = domain
        self._difficulties[qid] = difficulty

    @property
    def answers(self) -> dict[str, str]:
        return dict(self._answers)

    @property
    def formats(self) -> dict[str, str]:
        return dict(self._formats)

    @property
    def chunks(self) -> dict[str, list[str]]:
        return dict(self._chunks)

    @property
    def domains(self) -> dict[str, str]:
        return dict(self._domains)

    def load_from_json(self, path: str | Path) -> None:
        """Load gold standard from a JSON file.

        Expected format:
        [
            {
                "qid": "fin_a_001",
                "gold_answer": "A",
                "answer_format": "mcq",
                "domain": "financial_reports",
                "difficulty": "medium",
                "gold_chunks": ["chunk_001", "chunk_003"]
            },
            ...
        ]
        """
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, list):
            for item in data:
                self.add_question(
                    qid=item["qid"],
                    gold_answer=item["gold_answer"],
                    answer_format=item.get("answer_format", "mcq"),
                    gold_chunks=item.get("gold_chunks"),
                    domain=item.get("domain", ""),
                    difficulty=item.get("difficulty", "medium"),
                )
        elif isinstance(data, dict):
            for qid, item in data.items():
                self.add_question(
                    qid=qid,
                    gold_answer=item.get("gold_answer", item.get("answer", "")),
                    answer_format=item.get("answer_format", "mcq"),
                    gold_chunks=item.get("gold_chunks"),
                    domain=item.get("domain", ""),
                    difficulty=item.get("difficulty", "medium"),
                )

    def load_from_csv(self, path: str | Path) -> None:
        """Load gold answers from a CSV file (qid,answer format)."""
        import csv
        with open(path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                qid = row.get("qid", row.get("question_id", ""))
                answer = row.get("answer", row.get("gold_answer", ""))
                fmt = row.get("answer_format", "mcq")
                domain = row.get("domain", "")
                if qid and answer:
                    self.add_question(qid, answer, fmt, domain=domain)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return {
            "answers": self._answers,
            "formats": self._formats,
            "chunks": self._chunks,
            "domains": self._domains,
            "difficulties": self._difficulties,
        }

    def to_json(self, path: str | Path) -> None:
        """Save gold standard to JSON file."""
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    def __len__(self) -> int:
        return len(self._answers)


def load_gold_standard(
    path: str | Path,
    format: str = "auto",
) -> GoldStandard:
    """Load gold standard from a file.

    Args:
        path: Path to gold standard file.
        format: 'json', 'csv', or 'auto' (detected from extension).

    Returns:
        GoldStandard instance.
    """
    path = Path(path)
    if format == "auto":
        fmt = path.suffix.lower()
        format = "csv" if fmt == ".csv" else "json"

    gs = GoldStandard()
    if format == "csv":
        gs.load_from_csv(path)
    else:
        gs.load_from_json(path)

    return gs
