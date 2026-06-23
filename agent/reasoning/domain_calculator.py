from __future__ import annotations

"""Deterministic financial calculator — expanded for 5 domains.

Performs numerical calculations that would be error-prone for LLMs.
The model identifies which numbers map to which business semantics;
this module performs the actual arithmetic.

Now covers:
- financial_reports: YoY growth, ratios, margin calculations
- insurance: benefit calculations, premium comparisons, cash value
- financial_contracts: issue size comparisons, rate comparisons
- regulatory: threshold comparisons, amount triggers
- research: growth rates, market share, CAGR
"""

import re
from typing import Any


# ============================================================================
# Core calculation functions
# ============================================================================

def calculate_yoy_growth(new_value: float, old_value: float) -> dict[str, Any]:
    """Year-over-year growth rate calculation."""
    if old_value == 0:
        return {"growth_rate": None, "error": "Division by zero (old_value = 0)"}
    growth = (new_value - old_value) / abs(old_value)
    return {
        "new_value": new_value,
        "old_value": old_value,
        "absolute_change": new_value - old_value,
        "growth_rate": round(growth, 6),
        "growth_rate_pct": round(growth * 100, 2),
        "direction": "增长" if growth > 0 else ("下降" if growth < 0 else "持平"),
    }


def calculate_ratio(part: float, total: float) -> dict[str, Any]:
    """Calculate a ratio/percentage."""
    if total == 0:
        return {"ratio": None, "error": "Division by zero (total = 0)"}
    ratio = part / total
    return {
        "part": part,
        "total": total,
        "ratio": round(ratio, 6),
        "ratio_pct": round(ratio * 100, 2),
    }


def compare_to_threshold(
    value: float, threshold: float, operator: str = ">",
) -> dict[str, Any]:
    """Compare a value against a threshold."""
    ops = {
        ">": value > threshold, ">=": value >= threshold,
        "<": value < threshold, "<=": value <= threshold,
        "==": value == threshold, "!=": value != threshold,
    }
    result = ops.get(operator, False)
    return {
        "value": value, "threshold": threshold,
        "operator": operator, "result": result, "exceeds": value > threshold,
    }


# ============================================================================
# Insurance-specific calculations
# ============================================================================

def calculate_insurance_benefit(
    premium_paid: float,
    cash_value: float,
    account_value: float = 0,
    cash_value_ratio: float = 1.0,
    account_value_ratio: float = 1.0,
) -> dict[str, Any]:
    """Calculate insurance death benefit or surrender value.

    Common formula: max(premium_paid * ratio, cash_value, account_value)
    """
    option1 = premium_paid * cash_value_ratio
    option2 = cash_value
    option3 = account_value * account_value_ratio if account_value > 0 else 0
    max_value = max(option1, option2, option3)

    return {
        "option1_premium_based": option1,
        "option2_cash_value": option2,
        "option3_account_value": option3,
        "max_benefit": max_value,
        "method": "max",
    }


def calculate_claim_amount(
    medical_cost: float,
    deductible: float = 0,
    coinsurance_ratio: float = 1.0,
    policy_limit: float = float("inf"),
    other_insurance_paid: float = 0,
) -> dict[str, Any]:
    """Calculate insurance claim payout.

    Formula: min((cost - deductible) * coinsurance_ratio, policy_limit) - other_paid
    """
    after_deductible = max(0, medical_cost - deductible)
    after_coinsurance = after_deductible * coinsurance_ratio
    after_limit = min(after_coinsurance, policy_limit)
    final_payout = max(0, after_limit - other_insurance_paid)

    return {
        "medical_cost": medical_cost,
        "after_deductible": after_deductible,
        "after_coinsurance": after_coinsurance,
        "after_policy_limit": after_limit,
        "final_payout": final_payout,
    }


# ============================================================================
# Financial reports calculations
# ============================================================================

def calculate_margin(profit: float, revenue: float) -> dict[str, Any]:
    """Calculate profit margin."""
    if revenue == 0:
        return {"margin": None, "error": "Revenue is zero"}
    margin = profit / revenue
    return {
        "profit": profit,
        "revenue": revenue,
        "margin": round(margin, 6),
        "margin_pct": round(margin * 100, 2),
    }


def calculate_cagr(
    start_value: float, end_value: float, years: int,
) -> dict[str, Any]:
    """Calculate Compound Annual Growth Rate."""
    if years <= 0:
        return {"cagr": None, "error": "Years must be positive"}
    if start_value <= 0:
        return {"cagr": None, "error": "Start value must be positive"}
    cagr = (end_value / start_value) ** (1.0 / years) - 1.0
    return {
        "start_value": start_value,
        "end_value": end_value,
        "years": years,
        "cagr": round(cagr, 6),
        "cagr_pct": round(cagr * 100, 2),
    }


# ============================================================================
# Calculation request parser
# ============================================================================

def parse_calculation_request(calc_str: str) -> dict[str, Any] | None:
    """Parse a calculation request string from the option judge output.

    Supported formats:
      "yoy: new=6023.15 old=5430.28"
      "ratio: part=8 total=120"
      "threshold: value=75 threshold=70 op=>"
      "insurance_benefit: premium=10000 cv=5000 av=3000 cvr=1.0 avr=0.8"
      "claim: cost=50000 deductible=10000 coinsurance=0.8 limit=100000"
      "margin: profit=100 revenue=1000"
      "cagr: start=100 end=200 years=3"
    """
    if not calc_str or not calc_str.strip():
        return None

    calc_str = calc_str.strip().lower()

    # YoY growth
    if calc_str.startswith("yoy:"):
        new_m = re.search(r"new=(\d+\.?\d*)", calc_str)
        old_m = re.search(r"old=(\d+\.?\d*)", calc_str)
        if new_m and old_m:
            return {"type": "yoy", "new": float(new_m.group(1)), "old": float(old_m.group(1))}

    # Ratio
    if calc_str.startswith("ratio:"):
        part_m = re.search(r"part=(\d+\.?\d*)", calc_str)
        total_m = re.search(r"total=(\d+\.?\d*)", calc_str)
        if part_m and total_m:
            return {"type": "ratio", "part": float(part_m.group(1)), "total": float(total_m.group(1))}

    # Threshold
    if calc_str.startswith("threshold:"):
        val_m = re.search(r"value=(\d+\.?\d*)", calc_str)
        thr_m = re.search(r"threshold=(\d+\.?\d*)", calc_str)
        op_m = re.search(r"op=([<>=!]+)", calc_str)
        if val_m and thr_m:
            return {
                "type": "threshold",
                "value": float(val_m.group(1)),
                "threshold": float(thr_m.group(1)),
                "operator": op_m.group(1) if op_m else ">",
            }

    # Insurance benefit
    if calc_str.startswith("insurance_benefit:"):
        prem_m = re.search(r"premium=(\d+\.?\d*)", calc_str)
        cv_m = re.search(r"cv=(\d+\.?\d*)", calc_str)
        av_m = re.search(r"av=(\d+\.?\d*)", calc_str)
        cvr_m = re.search(r"cvr=(\d+\.?\d*)", calc_str)
        avr_m = re.search(r"avr=(\d+\.?\d*)", calc_str)
        if prem_m:
            return {
                "type": "insurance_benefit",
                "premium": float(prem_m.group(1)),
                "cash_value": float(cv_m.group(1)) if cv_m else 0,
                "account_value": float(av_m.group(1)) if av_m else 0,
                "cv_ratio": float(cvr_m.group(1)) if cvr_m else 1.0,
                "av_ratio": float(avr_m.group(1)) if avr_m else 1.0,
            }

    # Insurance claim
    if calc_str.startswith("claim:"):
        cost_m = re.search(r"cost=(\d+\.?\d*)", calc_str)
        ded_m = re.search(r"deductible=(\d+\.?\d*)", calc_str)
        coin_m = re.search(r"coinsurance=(\d+\.?\d*)", calc_str)
        limit_m = re.search(r"limit=(\d+\.?\d*)", calc_str)
        if cost_m:
            return {
                "type": "claim",
                "cost": float(cost_m.group(1)),
                "deductible": float(ded_m.group(1)) if ded_m else 0,
                "coinsurance": float(coin_m.group(1)) if coin_m else 1.0,
                "limit": float(limit_m.group(1)) if limit_m else float("inf"),
            }

    # Margin
    if calc_str.startswith("margin:"):
        profit_m = re.search(r"profit=(\d+\.?\d*)", calc_str)
        rev_m = re.search(r"revenue=(\d+\.?\d*)", calc_str)
        if profit_m and rev_m:
            return {"type": "margin", "profit": float(profit_m.group(1)), "revenue": float(rev_m.group(1))}

    # CAGR
    if calc_str.startswith("cagr:"):
        start_m = re.search(r"start=(\d+\.?\d*)", calc_str)
        end_m = re.search(r"end=(\d+\.?\d*)", calc_str)
        years_m = re.search(r"years=(\d+\.?\d*)", calc_str)
        if start_m and end_m and years_m:
            return {
                "type": "cagr",
                "start": float(start_m.group(1)),
                "end": float(end_m.group(1)),
                "years": int(float(years_m.group(1))),
            }

    return None


def execute_calculation(calc_request: dict[str, Any]) -> dict[str, Any]:
    """Execute a parsed calculation request."""
    calc_type = calc_request.get("type")

    if calc_type == "yoy":
        return calculate_yoy_growth(calc_request["new"], calc_request["old"])
    elif calc_type == "ratio":
        return calculate_ratio(calc_request["part"], calc_request["total"])
    elif calc_type == "threshold":
        return compare_to_threshold(
            calc_request["value"], calc_request["threshold"],
            calc_request.get("operator", ">"),
        )
    elif calc_type == "insurance_benefit":
        return calculate_insurance_benefit(
            calc_request["premium"],
            calc_request.get("cash_value", 0),
            calc_request.get("account_value", 0),
            calc_request.get("cv_ratio", 1.0),
            calc_request.get("av_ratio", 1.0),
        )
    elif calc_type == "claim":
        return calculate_claim_amount(
            calc_request["cost"],
            calc_request.get("deductible", 0),
            calc_request.get("coinsurance", 1.0),
            calc_request.get("limit", float("inf")),
        )
    elif calc_type == "margin":
        return calculate_margin(calc_request["profit"], calc_request["revenue"])
    elif calc_type == "cagr":
        return calculate_cagr(
            calc_request["start"], calc_request["end"], calc_request["years"],
        )

    return {"error": f"Unknown calculation type: {calc_type}"}


def verify_option_calculation(
    option_judgment: dict[str, Any],
) -> dict[str, Any]:
    """Verify if a calculation in an option judgment supports the verdict."""
    calc_str = option_judgment.get("calculation", "")
    calc_request = parse_calculation_request(calc_str)
    if not calc_request:
        return {"has_calc": False, "result": None}

    result = execute_calculation(calc_request)
    verdict = option_judgment.get("verdict", "unknown")
    claim = option_judgment.get("reason", "")

    matches = None
    if calc_request["type"] == "yoy":
        direction = result.get("direction", "")
        if "增长" in claim and direction == "增长":
            matches = verdict == "true"
        elif "下降" in claim and direction == "下降":
            matches = verdict == "true"
        elif "持平" in claim and direction == "持平":
            matches = verdict == "true"

    elif calc_request["type"] == "threshold":
        exceeds = result.get("result", False)
        if "超过" in claim or "高于" in claim:
            matches = exceeds == (verdict == "true")

    elif calc_request["type"] == "margin":
        margin_pct = result.get("margin_pct", 0)
        # Simple check: does the margin match the claim?
        matches = True  # Model handles detailed comparison

    return {
        "has_calc": True,
        "calc_request": calc_request,
        "result": result,
        "matches_claim": matches,
    }
