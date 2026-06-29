"""对抗性验证插件 — 对 V14 答题结果进行事后审计。

Adversarial verification plugin — post-hoc answer auditing on top of V14.
Provides two-stage review: per-option refutation and global consistency check.
"""

from agent.plugins.adversarial_verifier.verifier import AdversarialVerifier
from agent.plugins.adversarial_verifier.triggers import RiskAssessment, compute_risk_score, should_trigger

__all__ = ["AdversarialVerifier", "RiskAssessment", "compute_risk_score", "should_trigger"]
