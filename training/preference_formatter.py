"""Format validated preference pairs for DPO and KTO training.

The formatter is deliberately model-agnostic. It preserves audit metadata in each
JSONL row so training examples can be traced back to the same prompt and
retrieval snapshot used by the evidence gate.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    if hasattr(value, "model_dump"):
        try:
            return dict(value.model_dump(mode="json"))
        except TypeError:
            return dict(value.model_dump())
    if hasattr(value, "__dict__"):
        return {key: item for key, item in vars(value).items() if not key.startswith("_")}
    return {}


def _value(value: Any, key: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _candidate_text(candidate: Any) -> str:
    """Serialize an action sequence without losing structured arguments."""
    if isinstance(candidate, str):
        return candidate
    if isinstance(candidate, Mapping) and "text" in candidate:
        return str(candidate["text"])
    if hasattr(candidate, "text"):
        return str(candidate.text)
    if isinstance(candidate, (list, tuple)):
        rows = [_as_dict(item) if not isinstance(item, str) else item for item in candidate]
        return json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return json.dumps(_as_dict(candidate) or candidate, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass
class PreferenceExample:
    pair_id: str
    prompt: str
    chosen: str
    rejected: str = ""
    label: Optional[bool] = None
    loss_type: str = "dpo"
    source: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        if self.loss_type == "kto":
            payload["completion"] = payload.pop("chosen")
            payload.pop("rejected", None)
        return payload


@dataclass
class PreferenceDatasetReport:
    loss_type: str
    pair_count: int
    example_count: int
    eligible_pair_count: int
    weak_label_rejected: int = 0
    official_anchor_rejected: int = 0
    chosen_gate_failed: int = 0
    rejected_gate_failed: int = 0
    alignment_failed: int = 0
    duplicate_pair_count: int = 0
    reason_counts: Dict[str, int] = field(default_factory=dict)

    @property
    def alignment_rejected(self) -> int:
        return self.alignment_failed

    @property
    def rejected_diagnostic_failed(self) -> int:
        return self.rejected_gate_failed

    @property
    def duplicate_rejected(self) -> int:
        return self.duplicate_pair_count

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class PreferenceFormatter:
    """Convert gated pairs into DPO rows or two labelled KTO rows per pair."""

    def __init__(self, loss_type: str = "dpo") -> None:
        normalized = str(loss_type or "dpo").strip().lower()
        if normalized not in {"dpo", "kto"}:
            raise ValueError("loss_type must be 'dpo' or 'kto'")
        self.loss_type = normalized

    def format_pair(self, pair: Any) -> List[PreferenceExample]:
        pair_id = str(_value(pair, "pair_id", _value(pair, "id", "")) or "")
        pair_metadata = dict(_value(pair, "metadata", {}) or {})
        prompt = str(_value(pair, "prompt", _value(pair, "question", pair_metadata.get("prompt", _value(pair, "prompt_hash", "")))) or "")
        chosen = _value(pair, "chosen", _value(pair, "chosen_text", ""))
        rejected = _value(pair, "rejected", _value(pair, "rejected_text", ""))
        source = str(_value(pair, "source", "") or "")
        metadata = pair_metadata
        for name in ("prompt_hash", "task_type", "retrieval_snapshot", "retrieval_snapshot_id", "dataset_version", "confidence", "is_training_gold", "eligibility"):
            value = _value(pair, name, None)
            if value is not None:
                metadata.setdefault(name, value)
        chosen_text = _candidate_text(chosen)
        rejected_text = _candidate_text(rejected)
        if self.loss_type == "dpo":
            return [PreferenceExample(pair_id, prompt, chosen_text, rejected_text, None, "dpo", source, metadata)]
        return [
            PreferenceExample(f"{pair_id}:chosen", prompt, chosen_text, label=True, loss_type="kto", source=source, metadata={**metadata, "pair_id": pair_id, "preference": "chosen"}),
            PreferenceExample(f"{pair_id}:rejected", prompt, rejected_text, label=False, loss_type="kto", source=source, metadata={**metadata, "pair_id": pair_id, "preference": "rejected"}),
        ]

    def format_pairs(self, pairs: Iterable[Any]) -> List[PreferenceExample]:
        if hasattr(pairs, "pairs"):
            pairs = getattr(pairs, "pairs")
        rows: List[PreferenceExample] = []
        for pair in pairs:
            rows.extend(self.format_pair(pair))
        return rows

    def format_dataset(self, dataset: Any) -> List[PreferenceExample]:
        """Format the accepted pairs of a PreferenceDataset and retain its audit report."""
        return self.format_pairs(getattr(dataset, "pairs", dataset))

    def write_jsonl(self, pairs: Iterable[Any], path: str | Path) -> Dict[str, Any]:
        rows = self.format_pairs(pairs)
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row.to_dict(), ensure_ascii=False, sort_keys=True) + "\n")
        return {"loss_type": self.loss_type, "example_count": len(rows), "path": str(target)}


def format_preference_pairs(pairs: Iterable[Any], *, loss_type: str = "dpo") -> List[Dict[str, Any]]:
    return [row.to_dict() for row in PreferenceFormatter(loss_type).format_pairs(pairs)]


__all__ = ["PreferenceExample", "PreferenceDatasetReport", "PreferenceFormatter", "format_preference_pairs"]
