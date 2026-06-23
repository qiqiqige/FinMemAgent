from __future__ import annotations

"""Conflict ledger — detects and records evidence conflicts.

Triggers conditions: numeric conflicts (>10% difference), obligation
contradictions (应当 vs 不得), evidence sufficiency warnings.
These trigger the Verifier step in the ISR chain.
"""

from typing import Any

from agent.schemas import FactRecord


class ConflictLedger:
    """Detects and records conflicts across evidence facts."""

    def __init__(self):
        self._conflicts: list[dict[str, Any]] = []
        self._warnings: list[str] = []

    def check_numeric_conflicts(self, facts: list[FactRecord]) -> list[dict[str, Any]]:
        """Check for numeric conflicts among facts of the same metric."""
        conflicts: list[dict[str, Any]] = []
        numeric_facts = [f for f in facts if f.fact_type == "numeric"]

        for i, fa in enumerate(numeric_facts):
            for j, fb in enumerate(numeric_facts):
                if j <= i:
                    continue
                # Simple: same unit and >10% difference
                if fa.unit == fb.unit and fa.value_norm and fb.value_norm:
                    diff = abs(fa.value_norm - fb.value_norm)
                    avg = (abs(fa.value_norm) + abs(fb.value_norm)) / 2
                    if avg > 0 and diff / avg > 0.10:
                        conflicts.append({
                            "type": "numeric_conflict",
                            "fact_a": fa.to_dict(),
                            "fact_b": fb.to_dict(),
                            "rel_diff": round(diff / avg, 4),
                        })

        self._conflicts.extend(conflicts)
        return conflicts

    def check_obligation_conflicts(self, facts: list[FactRecord]) -> list[dict[str, Any]]:
        """Check for contradictory obligations (应当 vs 不得)."""
        conflicts: list[dict[str, Any]] = []
        oblig_facts = [f for f in facts if f.fact_type == "obligation"]

        must_terms = {"must", "forbidden"}
        for i, fa in enumerate(oblig_facts):
            for j, fb in enumerate(oblig_facts):
                if j <= i:
                    continue
                cat_a = str(fa.object_value)
                cat_b = str(fb.object_value)
                if {cat_a, cat_b} == {"must", "forbidden"}:
                    conflicts.append({
                        "type": "obligation_conflict",
                        "fact_a": fa.to_dict(),
                        "fact_b": fb.to_dict(),
                        "detail": f"'{fa.predicate}' vs '{fb.predicate}'",
                    })

        self._conflicts.extend(conflicts)
        return conflicts

    def check_sufficiency(self, option_coverage: dict[str, float]) -> list[str]:
        """Check if evidence coverage is sufficient for all options."""
        warnings: list[str] = []
        for letter, cov in option_coverage.items():
            if cov < 0.2:
                warnings.append(f"Option {letter}: low evidence coverage ({cov:.1%})")
        self._warnings.extend(warnings)
        return warnings

    def should_trigger_verifier(self) -> bool:
        """Determine whether the verifier step should be triggered."""
        return bool(self._conflicts) or bool(self._warnings)

    def get_conflicts(self) -> list[dict[str, Any]]:
        return list(self._conflicts)

    def get_warnings(self) -> list[str]:
        return list(self._warnings)

    def clear(self) -> None:
        self._conflicts.clear()
        self._warnings.clear()


def check_conflicts(
    facts: list[FactRecord],
    option_coverage: dict[str, float] | None = None,
) -> tuple[list[dict[str, Any]], list[str], bool]:
    """Convenience function: run all conflict checks.

    Returns (conflicts, warnings, should_trigger_verifier).
    """
    ledger = ConflictLedger()
    ledger.check_numeric_conflicts(facts)
    ledger.check_obligation_conflicts(facts)
    if option_coverage:
        ledger.check_sufficiency(option_coverage)
    return (
        ledger.get_conflicts(),
        ledger.get_warnings(),
        ledger.should_trigger_verifier(),
    )
