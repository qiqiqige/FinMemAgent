from __future__ import annotations

"""Adaptive Token Budget (ATB) allocator — simplified for 7-step pipeline.

With the new single-call reasoning architecture:
- Only 1-2 Qwen calls per question (down from 3-5)
- Evidence budget increased slightly for better retrieval quality
- Reasoning budget reduced (no verifier, self-check, compression calls)
- Total per-question tokens: ~4000-9000 (down from ~6000-17000)

Thread-safe: _spent is protected by a threading.Lock.
"""

import threading
from typing import Any

from agent.schemas import QuestionRecord, TokenBudget


DOMAIN_COMPLEXITY: dict[str, float] = {
    "regulatory": 5.0,            # Increased: precise clause matching needs more context
    "insurance": 4.0,             # Increased: calculation-heavy
    "financial_reports": 3.0,     # Increased: table-heavy
    "financial_contracts": 2.5,   # Slight increase
    "research": 2.0,              # Slight increase
}

# Adjusted budget table for simplified pipeline
# - evidence: increased for better retrieval (fewer API calls = more budget for context)
# - reasoning: reduced (single call instead of 3-5)
# - verify: removed (rule-based post-processing is free)
BUDGET_TABLE: dict[tuple[str, str], dict[str, int]] = {
    ("easy", "A"):    {"evidence": 4000,  "reasoning": 2000,  "verify": 0},
    ("medium", "A"):  {"evidence": 5500,  "reasoning": 3000,  "verify": 0},
    ("hard", "A"):    {"evidence": 7000,  "reasoning": 4500,  "verify": 0},
    ("easy", "B"):    {"evidence": 5000,  "reasoning": 2500,  "verify": 0},
    ("medium", "B"):  {"evidence": 6500,  "reasoning": 3500,  "verify": 0},
    ("hard", "B"):    {"evidence": 8500,  "reasoning": 5000,  "verify": 0},
}


class AdaptiveTokenBudget:
    """Adaptive per-question token budget allocator."""

    def __init__(self, config: dict[str, Any] | None = None):
        cfg = config or {}
        budget_cfg = cfg.get("budget", {})
        self.weights = budget_cfg.get("difficulty_weights", {
            "cross_doc": 0.25,
            "has_calculation": 0.20,
            "option_length": 0.15,
            "has_negative": 0.15,
            "domain_complexity": 0.15,
            "is_multi_select": 0.05,
            "option_count": 0.05,
        })
        thresholds = budget_cfg.get("thresholds", {})
        self.threshold_hard = thresholds.get("hard", 0.7)
        self.threshold_medium = thresholds.get("medium", 0.4)
        self.total_budget = budget_cfg.get("total_budget", 5_000_000)
        self._spent = 0
        self._lock = threading.Lock()

    def estimate_difficulty(self, question: QuestionRecord) -> str:
        """Estimate question difficulty using 7 weighted features."""
        features: dict[str, float] = {}

        # Feature 1: Cross-document comparison
        features["cross_doc"] = 1.0 if len(question.doc_ids) > 1 else 0.0

        # Feature 2: Numerical calculation keywords
        calc_kw = [
            "计算", "比例", "金额", "同比", "占比", "增长", "下降",
            "差额", "增长率", "变化", "上升", "减少", "多少",
            "保险金", "赔付", "现金价值", "退保",
        ]
        features["has_calculation"] = (
            1.0 if any(kw in question.question for kw in calc_kw) else 0.0
        )

        # Feature 3: Option text complexity
        opt_lens = [len(opt) for opt in question.options.values()]
        avg_len = sum(opt_lens) / max(len(opt_lens), 1)
        features["option_length"] = min(1.0, avg_len / 200.0)

        # Feature 4: Negative expressions
        neg_kw = ["不", "未", "无", "不得", "无需", "并非", "错误", "不是"]
        has_neg = any(
            any(kw in opt for kw in neg_kw)
            for opt in question.options.values()
        )
        features["has_negative"] = 1.0 if has_neg else 0.0

        # Feature 5: Domain base complexity
        domain_score = DOMAIN_COMPLEXITY.get(question.domain, 1.0)
        features["domain_complexity"] = min(1.0, domain_score / 3.0)

        # Feature 6: Multi-select (harder)
        features["is_multi_select"] = 1.0 if question.answer_format == "multi" else 0.0

        # Feature 7: Option count
        features["option_count"] = min(1.0, len(question.options) / 6.0)

        weights = {
            "cross_doc": self.weights.get("cross_doc", 0.25),
            "has_calculation": self.weights.get("has_calculation", 0.20),
            "option_length": self.weights.get("option_length", 0.15),
            "has_negative": self.weights.get("has_negative", 0.15),
            "domain_complexity": self.weights.get("domain_complexity", 0.15),
            "is_multi_select": self.weights.get("is_multi_select", 0.05),
            "option_count": self.weights.get("option_count", 0.05),
        }

        score = sum(weights.get(k, 0.1) * v for k, v in features.items())

        if score >= self.threshold_hard:
            return "hard"
        elif score >= self.threshold_medium:
            return "medium"
        return "easy"

    def allocate(self, question: QuestionRecord) -> TokenBudget:
        """Allocate token budget based on difficulty and split."""
        difficulty = self.estimate_difficulty(question)
        split = question.split if question.split else "A"
        budget_dict = BUDGET_TABLE.get(
            (difficulty, split),
            BUDGET_TABLE[("medium", "A")],
        )
        return TokenBudget(
            evidence=budget_dict["evidence"],
            reasoning=budget_dict["reasoning"],
            verify=budget_dict["verify"],
        )

    def report_spent(self, tokens: int) -> None:
        """Thread-safe token accounting."""
        with self._lock:
            self._spent += tokens

    @property
    def spent(self) -> int:
        with self._lock:
            return self._spent

    @property
    def remaining(self) -> int:
        with self._lock:
            return max(0, self.total_budget - self._spent)

    def allocate_with_check(self, question: QuestionRecord) -> TokenBudget | None:
        """Allocate budget only if enough headroom remains."""
        budget = self.allocate(question)
        estimated = budget.evidence + budget.reasoning + budget.verify
        with self._lock:
            if self._spent + estimated > self.total_budget * 0.95:
                return None
        return budget
