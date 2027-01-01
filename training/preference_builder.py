"""Build auditable preference datasets from aligned candidate pairs."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping

from .preference_contracts import PreferenceDatasetReport, PreferencePair
from .preference_gate import PreferenceGate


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
    return dict(value.__dict__)


def _hash_pair(pair: PreferencePair) -> str:
    payload = json.dumps(pair.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


@dataclass
class PreferenceDataset:
    pairs: List[PreferencePair] = field(default_factory=list)
    report: PreferenceDatasetReport = field(default_factory=PreferenceDatasetReport)
    dataset_version: str = "preference-v1"

    def summary(self) -> Dict[str, Any]:
        payload = self.report.to_dict()
        payload["dataset_version"] = self.dataset_version
        return payload

    def to_examples(self, *, loss_type: str = "dpo") -> List[Dict[str, Any]]:
        normalized_loss = str(loss_type).lower()
        if normalized_loss not in {"dpo", "kto"}:
            raise ValueError("loss_type must be dpo or kto")
        examples: List[Dict[str, Any]] = []
        for pair in self.pairs:
            base = {
                "pair_id": pair.pair_id,
                "prompt_hash": pair.prompt_hash,
                "task_type": pair.task_type,
                "prompt": pair.metadata.get("prompt", pair.prompt_hash),
                "chosen": json.dumps(pair.chosen.to_dict(), ensure_ascii=False, sort_keys=True),
                "rejected": json.dumps(pair.rejected.to_dict(), ensure_ascii=False, sort_keys=True),
                "metadata": {"source": pair.source, "dataset_version": self.dataset_version, "is_training_gold": pair.is_training_gold},
            }
            if normalized_loss == "kto":
                base["label"] = True
            examples.append(base)
        return examples

    def write_jsonl(self, path: str | Path, *, loss_type: str = "dpo") -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        rows = self.to_examples(loss_type=loss_type)
        target.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows), encoding="utf-8")
        return target


class PreferenceDatasetBuilder:
    def __init__(self, *, dataset_version: str = "preference-v1", gate: PreferenceGate | None = None) -> None:
        self.dataset_version = dataset_version
        self.gate = gate or PreferenceGate()

    def build(self, records: Iterable[Any]) -> PreferenceDataset:
        report = PreferenceDatasetReport()
        accepted: List[PreferencePair] = []
        seen = set()
        for raw in records:
            report.pair_count += 1
            try:
                pair = raw if isinstance(raw, PreferencePair) else PreferencePair.from_dict(_as_dict(raw))
            except (TypeError, ValueError, KeyError) as exc:
                report.alignment_rejected += 1
                report.add_reasons(["pair_parse_error"])
                continue
            pair.dataset_version = pair.dataset_version or self.dataset_version
            pair_hash = pair.pair_id or _hash_pair(pair)
            if pair_hash in seen:
                report.duplicate_rejected += 1
                report.add_reasons(["duplicate_pair"])
                continue
            seen.add(pair_hash)
            result = self.gate.evaluate(pair)
            report.add_reasons(result.reason_codes)
            if pair.source in {"weak_label", "official_anchor", "deepseek_review"}:
                report.weak_label_rejected += 1
            if not result.chosen_pass:
                report.chosen_gate_failed += 1
            if not result.rejected_diagnostic_pass:
                report.rejected_diagnostic_failed += 1
            if result.eligible:
                accepted.append(pair)
                report.eligible_pair_count += 1
        return PreferenceDataset(accepted, report, self.dataset_version)


def build_preference_dataset(records: Iterable[Any], **kwargs: Any) -> PreferenceDataset:
    return PreferenceDatasetBuilder(**kwargs).build(records)


__all__ = ["PreferenceDataset", "PreferenceDatasetBuilder", "build_preference_dataset"]
