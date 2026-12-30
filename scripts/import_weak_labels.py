from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.rl.weak_labels import normalize_weak_label, weak_label_eligibility


def _read_json_values(path: Path):
    """Read JSONL and pretty-printed concatenated JSON objects."""
    text = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    offset = 0
    while offset < len(text):
        while offset < len(text) and text[offset].isspace():
            offset += 1
        if offset >= len(text):
            break
        value, end = decoder.raw_decode(text, offset)
        yield value
        offset = end


def main() -> None:
    parser = argparse.ArgumentParser(description="Import uncertain model labels as weak labels")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--source", default="deepseek_review")
    args = parser.parse_args()
    rows = []
    for index, row in enumerate(_read_json_values(args.input), 1):
        if not isinstance(row, dict):
            raise ValueError(f"invalid label at item {index}: expected object")
        try:
            label = normalize_weak_label(row, source=args.source)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid label at item {index}: {exc}") from exc
        value = label.as_dict()
        value["eligibility"] = weak_label_eligibility(label)
        rows.append(value)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"rows": len(rows), "output": str(args.output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
