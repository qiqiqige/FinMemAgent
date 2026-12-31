from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from evaluation.quality_metrics import aggregate_quality_report
from evaluation.review_dataset import load_evaluation_records


def build_report(input_path: Path, output_path: Path, dataset_version: str | None = None) -> dict[str, Any]:
    dataset = load_evaluation_records(input_path, dataset_version=dataset_version)
    report = aggregate_quality_report(
        dataset.records,
        dataset_version=dataset.dataset_version,
        input_hash=dataset.source_manifest.get("file_hash", dataset.input_hash),
        config={"input": str(input_path), "record_count": len(dataset.records)},
    )
    report["source_manifest"] = dataset.source_manifest
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run auditable no-gold evaluation")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dataset-version", default=None)
    args = parser.parse_args()
    report = build_report(args.input, args.output, args.dataset_version)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
