"""Build tool-selection SFT examples from structured agent trajectories.

The builder keeps action supervision separate from answer supervision. It accepts
mapping-like records and dataclass/Pydantic objects so trace exporters can evolve
without forcing a training dependency into the runtime.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field, is_dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


_ALLOWED_ELIGIBILITY = {"eligible", "training", "analysis_only"}
_BLOCKED_SOURCES = {"weak_label", "official_anchor"}


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if hasattr(value, "model_dump"):
        try:
            return dict(value.model_dump(mode="json"))
        except TypeError:
            return dict(value.model_dump())
    if hasattr(value, "to_dict"):
        return dict(value.to_dict())
    if is_dataclass(value):
        return asdict(value)
    return {name: getattr(value, name) for name in dir(value) if not name.startswith("_") and not callable(getattr(value, name))}


def _stable_hash(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _action_dict(action: Any) -> Dict[str, Any]:
    return _as_dict(action)


def _trajectory_actions(record: Mapping[str, Any]) -> List[Dict[str, Any]]:
    actions = record.get("actions") or record.get("tool_actions") or record.get("steps") or []
    return [_action_dict(action) for action in actions]


def _is_eligible(record: Mapping[str, Any], *, require_training_gold: bool) -> bool:
    source = str(record.get("source", "live_trace"))
    if source in _BLOCKED_SOURCES:
        return False
    eligibility = record.get("eligibility", "eligible")
    if eligibility is False or str(eligibility).lower() in {"ineligible", "excluded", "analysis_only"}:
        return False
    if require_training_gold and not bool(record.get("is_training_gold", False)):
        return False
    if bool(record.get("scope_leak", False)) or float(record.get("scope_leak_rate", 0.0) or 0.0) > 0.0:
        return False
    return True


@dataclass
class ToolActionExample:
    trajectory_id: str
    step_id: str
    agent_role: str
    observation: Dict[str, Any]
    target_action: Dict[str, Any]
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def prompt(self) -> str:
        return json.dumps({"observation": self.observation, "allowed_actions": self.metadata.get("allowed_actions", [])}, ensure_ascii=False, sort_keys=True)

    @property
    def target(self) -> str:
        return json.dumps(self.target_action, ensure_ascii=False, sort_keys=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "trajectory_id": self.trajectory_id,
            "step_id": self.step_id,
            "agent_role": self.agent_role,
            "prompt": self.prompt,
            "target": self.target,
            "observation": self.observation,
            "target_action": self.target_action,
            "metadata": self.metadata,
        }


@dataclass
class ToolActionDataset:
    examples: List[ToolActionExample] = field(default_factory=list)
    dataset_version: str = "tool-action-sft-v1"
    source_counts: Dict[str, int] = field(default_factory=dict)

    def to_jsonl(self) -> str:
        return "".join(json.dumps(example.to_dict(), ensure_ascii=False, sort_keys=True) + "\n" for example in self.examples)

    def write_jsonl(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.to_jsonl(), encoding="utf-8")
        return target

    def summary(self) -> Dict[str, Any]:
        return {
            "dataset_version": self.dataset_version,
            "example_count": len(self.examples),
            "source_counts": dict(self.source_counts),
            "trajectory_count": len({example.trajectory_id for example in self.examples}),
            "gold_example_count": sum(bool(example.metadata.get("is_training_gold")) for example in self.examples),
        }


class ToolActionDatasetBuilder:
    def __init__(self, *, dataset_version: str = "tool-action-sft-v1", allowed_actions: Optional[Sequence[str]] = None) -> None:
        self.dataset_version = dataset_version
        self.allowed_actions = list(allowed_actions or [])

    def build(self, records: Iterable[Any], *, require_training_gold: bool = False) -> ToolActionDataset:
        examples: List[ToolActionExample] = []
        source_counts: Dict[str, int] = {}
        for raw_record in records:
            record = _as_dict(raw_record)
            if not _is_eligible(record, require_training_gold=require_training_gold):
                continue
            actions = _trajectory_actions(record)
            trajectory_id = str(record.get("trajectory_id") or record.get("trace_id") or _stable_hash(record))
            source = str(record.get("source", "live_trace"))
            source_counts[source] = source_counts.get(source, 0) + 1
            previous_observation: Dict[str, Any] = {
                "question_hash": record.get("question_hash"),
                "dataset_version": record.get("dataset_version"),
                "final_scope": record.get("final_scope"),
            }
            for index, action in enumerate(actions):
                action_type = str(action.get("action_type") or action.get("tool_name") or "").strip()
                if not action_type:
                    continue
                step_id = str(action.get("step_id") or f"step-{index + 1}")
                observation = dict(previous_observation)
                observation.update({
                    "observation_digest": action.get("observation_digest"),
                    "previous_action": actions[index - 1].get("action_type") if index else None,
                    "token_budget_before": action.get("token_budget_before"),
                    "evidence_quality_gate": action.get("evidence_quality_gate"),
                })
                target = {
                    "action_type": action_type,
                    "tool_name": action.get("tool_name"),
                    "arguments": action.get("arguments", {}),
                    "next_action": action.get("next_action"),
                    "stop_reason": action.get("stop_reason"),
                }
                metadata = {
                    "source": source,
                    "eligibility": record.get("eligibility", "eligible"),
                    "is_training_gold": bool(record.get("is_training_gold", False)),
                    "confidence": record.get("confidence"),
                    "allowed_actions": list(self.allowed_actions),
                    "evidence_ids": action.get("evidence_ids", []),
                    "citation_support_rate": record.get("citation_support_rate", action.get("citation_support_rate")),
                    "unsupported_claim_rate": record.get("unsupported_claim_rate", action.get("unsupported_claim_rate")),
                }
                examples.append(ToolActionExample(trajectory_id, step_id, str(action.get("agent_role", record.get("agent_role", ""))), observation, target, metadata))
                previous_observation = {"last_action": action_type, "last_result_status": action.get("result_status"), "failure_code": action.get("failure_code")}
        return ToolActionDataset(examples, self.dataset_version, source_counts)


def load_trajectory_jsonl(path: str | Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def build_tool_action_dataset(records: Iterable[Any], **kwargs: Any) -> ToolActionDataset:
    return ToolActionDatasetBuilder(**{key: kwargs.pop(key) for key in ("dataset_version", "allowed_actions") if key in kwargs}).build(records, **kwargs)


__all__ = ["ToolActionExample", "ToolActionDataset", "ToolActionDatasetBuilder", "load_trajectory_jsonl", "build_tool_action_dataset"]
