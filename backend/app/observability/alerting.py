"""Threshold alerts with cooldown and deduplication."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional


@dataclass(frozen=True)
class AlertRule:
    name: str
    metric: str
    threshold: float
    comparison: str = "gte"
    severity: str = "warning"
    cooldown_seconds: float = 60.0
    dedupe_key: str = ""

    def matches(self, value: float) -> bool:
        if self.comparison == "gt":
            return value > self.threshold
        if self.comparison == "lt":
            return value < self.threshold
        if self.comparison == "lte":
            return value <= self.threshold
        return value >= self.threshold


@dataclass(frozen=True)
class AlertEvent:
    rule: str
    metric: str
    value: float
    threshold: float
    severity: str
    dedupe_key: str
    fired_at: str
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class AlertManager:
    def __init__(self, rules: Iterable[AlertRule] = ()) -> None:
        self.rules = list(rules)
        self._last_fired: Dict[str, float] = {}

    def add_rule(self, rule: AlertRule) -> AlertRule:
        self.rules.append(rule)
        return rule

    def evaluate(self, metrics: Dict[str, float], *, now: Optional[float] = None, metadata: Optional[Dict[str, Any]] = None) -> List[AlertEvent]:
        current = float(now if now is not None else datetime.now(timezone.utc).timestamp())
        events: List[AlertEvent] = []
        for rule in self.rules:
            if rule.metric not in metrics:
                continue
            value = float(metrics[rule.metric])
            if not rule.matches(value):
                continue
            key = rule.dedupe_key or rule.name
            last = self._last_fired.get(key)
            if last is not None and current - last < max(0.0, rule.cooldown_seconds):
                continue
            self._last_fired[key] = current
            events.append(AlertEvent(rule.name, rule.metric, value, rule.threshold, rule.severity, key, datetime.fromtimestamp(current, timezone.utc).isoformat(), dict(metadata or {})))
        return events


__all__ = ["AlertRule", "AlertEvent", "AlertManager"]
