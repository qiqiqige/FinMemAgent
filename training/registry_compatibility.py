"""Compatibility checks for policy bundles and adapter artifacts."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Mapping, Optional

from .policy_registry import stable_fingerprint


def _as_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    for method in ("to_dict", "model_dump"):
        if hasattr(value, method):
            fn = getattr(value, method)
            try:
                result = fn(mode="json") if method == "model_dump" else fn()
            except TypeError:
                result = fn()
            if isinstance(result, Mapping):
                return dict(result)
    if hasattr(value, "__dict__"):
        return {key: item for key, item in vars(value).items() if not key.startswith("_")}
    return {}


def _first(mapping: Mapping[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        value = mapping.get(name)
        if value not in (None, ""):
            return value
    return default


def _lookup_artifact(artifacts: Any, artifact_id: str) -> Dict[str, Any]:
    if not artifacts or not artifact_id:
        return {}
    getter = getattr(artifacts, "get", None)
    if callable(getter):
        return _as_dict(getter(artifact_id) or {})
    if isinstance(artifacts, Mapping):
        return _as_dict(artifacts.get(artifact_id, {}))
    return {}


@dataclass(frozen=True)
class CompatibilityRequest:
    base_model: str = ""
    architecture: str = ""
    tokenizer_fingerprint: str = ""
    task_type: str = ""
    evidence_reward_version: str = ""
    runtime_constraints: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CompatibilityReport:
    compatible: bool
    reasons: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)
    mismatches: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    bundle_fingerprint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def __bool__(self) -> bool:
        return self.compatible


class CompatibilityChecker:
    """Check model, tokenizer, task and evidence reward constraints."""

    def check(
        self,
        bundle: Any,
        request: CompatibilityRequest | Mapping[str, Any] | None = None,
        artifacts: Optional[Mapping[str, Any]] = None,
    ) -> CompatibilityReport:
        payload = _as_dict(bundle)
        request_payload = _as_dict(request or {})
        adapter = payload.get("adapter") or payload.get("adapter_artifact") or {}
        merged = {**payload, **_as_dict(adapter)}
        adapter_id = _first(payload, "adapter_id", "adapter_artifact_id") or _first(merged, "artifact_id")
        adapter_payload = _lookup_artifact(artifacts, str(adapter_id or ""))
        if adapter_payload:
            merged = {**merged, **adapter_payload}
        reward_payload = _lookup_artifact(artifacts, str(_first(payload, "reward_artifact_id") or ""))
        expected = {
            "base_model": _first(request_payload, "base_model", "target_base_model"),
            "architecture": _first(request_payload, "architecture", "target_architecture"),
            "tokenizer_fingerprint": _first(request_payload, "tokenizer_fingerprint", "target_tokenizer_fingerprint"),
            "task_type": _first(request_payload, "task_type", "target_task_type"),
            "evidence_reward_version": _first(request_payload, "evidence_reward_version", "reward_version"),
        }
        actual = {
            "base_model": _first(merged, "base_model", "model_name"),
            "architecture": _first(merged, "architecture", "model_architecture"),
            "tokenizer_fingerprint": _first(merged, "tokenizer_fingerprint", "tokenizer_hash"),
            "task_type": _first(merged, "task_type"),
            "evidence_reward_version": _first(merged, "evidence_reward_version", "reward_version") or reward_payload.get("version"),
        }
        reasons: list[str] = []
        missing: list[str] = []
        mismatches: Dict[str, Dict[str, Any]] = {}
        for key, required in expected.items():
            if not required:
                continue
            observed = actual.get(key)
            if observed in (None, ""):
                missing.append(key)
                reasons.append(f"{key}_missing")
            elif str(observed) != str(required):
                mismatches[key] = {"expected": required, "actual": observed}
                reasons.append(f"{key}_mismatch")
        runtime = _as_dict(request_payload.get("runtime_constraints"))
        observed_runtime = _as_dict(merged.get("runtime_constraints"))
        for key, required in runtime.items():
            if observed_runtime.get(key) != required:
                mismatches[f"runtime.{key}"] = {"expected": required, "actual": observed_runtime.get(key)}
                reasons.append(f"runtime_{key}_mismatch")
        return CompatibilityReport(
            compatible=not reasons,
            reasons=reasons,
            missing_fields=missing,
            mismatches=mismatches,
            bundle_fingerprint=str(payload.get("fingerprint") or stable_fingerprint(payload)),
        )

    validate = check


def replay_artifacts(snapshot: Mapping[str, Any], artifacts: Mapping[str, Any]) -> Dict[str, Any]:
    entries = snapshot.get("artifacts", []) or []
    if isinstance(entries, Mapping):
        entries = [{"artifact_id": key, **_as_dict(value)} for key, value in entries.items()]
    missing: list[str] = []
    drift: list[str] = []
    for entry in entries:
        item = _as_dict(entry)
        artifact_id = str(_first(item, "artifact_id", "id", default=""))
        expected = str(item.get("fingerprint") or "")
        found = _as_dict(artifacts.get(artifact_id, {}))
        if not found:
            missing.append(artifact_id)
            continue
        actual = str(found.get("fingerprint") or stable_fingerprint(found))
        if expected and expected != actual:
            drift.append(artifact_id)
    return {"replayable": not missing and not drift, "missing_ids": missing, "drift_ids": drift, "drift_count": len(missing) + len(drift)}


__all__ = ["CompatibilityRequest", "CompatibilityReport", "CompatibilityChecker", "replay_artifacts"]
