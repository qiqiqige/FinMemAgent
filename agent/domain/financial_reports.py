"""Financial report numeric normalization and deterministic comparison helpers."""

from __future__ import annotations

import re


_UNIT_MULTIPLIERS = {
    "元": 1,
    "千元": 1_000,
    "百万元": 1_000_000,
    "万元": 10_000,
    "亿元": 100_000_000,
}



def normalize_numeric_value(text: str, unit: str = "元") -> float:
    """Parse a Chinese numeric string (e.g. "12.3 亿元") into a float in the base unit."""
    cleaned = re.sub(r"[^0-9.\-]", "", text or "")
    if cleaned in {"", ".", "-"}:
        raise ValueError(f"Cannot parse numeric value: {text!r}")
    return float(cleaned) * _UNIT_MULTIPLIERS.get(unit, 1)



def compare_growth(current: float, previous: float, tolerance: float = 1e-9) -> str:
    """Deterministic year-over-year direction: "increase", "decrease", or "flat"."""
    if current > previous + tolerance:
        return "increase"
    if current < previous - tolerance:
        return "decrease"
    return "flat"



def ratio_exceeds(numerator: float, denominator: float, threshold: float) -> bool:
    """Check whether numerator / denominator exceeds a given threshold.

    Raises ZeroDivisionError when denominator is zero.
    """
    if denominator == 0:
        raise ZeroDivisionError("denominator is zero")
    return numerator / denominator > threshold
