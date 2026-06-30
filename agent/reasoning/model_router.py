from __future__ import annotations

"""Model Router — intelligent model selection for different pipeline stages.

Maps each pipeline task to the appropriate Qwen model tier based on:
- Task complexity (rerank=simple, verify=complex)
- Question difficulty (easy → fast, hard → reasoning)
- Configurable stage→tier routing in default.yaml

Industry reference: Cascaded LLM inference, speculative decoding lite.
"""

from dataclasses import dataclass, field
from typing import Any


# ============================================================================
# Model Tier Configuration
# ============================================================================

@dataclass
class ModelTier:
    """Configuration for a single model tier."""
    name: str = "qwen3.6-flash"
    temperature: float = 0.0
    max_tokens: int = 2048


@dataclass
class ModelMatrixConfig:
    """Multi-model routing configuration."""
    fast: ModelTier = field(default_factory=lambda: ModelTier(
        name="qwen3.6-flash", temperature=0.0, max_tokens=2048,
    ))
    standard: ModelTier = field(default_factory=lambda: ModelTier(
        name="qwen3.6-plus", temperature=0.0, max_tokens=4096,
    ))
    reasoning: ModelTier = field(default_factory=lambda: ModelTier(
        name="qwen3.6-plus", temperature=0.0, max_tokens=4096,
    ))

    # Stage → tier routing table
    stage_routing: dict[str, str] = field(default_factory=lambda: {
        "rerank":              "fast",
        "extract_facts":       "fast",
        "compress":            "fast",
        "self_check":          "fast",
        "consolidate":         "fast",
        "doc_summary":         "fast",
        "option_judge_easy":   "fast",
        "option_judge_medium": "standard",
        "option_judge_hard":   "reasoning",
        "verify":              "standard",
        "consistency":         "fast",
    })

    @classmethod
    def from_yaml(cls, yaml_config: dict[str, Any]) -> "ModelMatrixConfig":
        """Build from YAML model_matrix section."""
        mm = yaml_config.get("model_matrix", {})

        def _tier(key: str, defaults: dict[str, Any]) -> ModelTier:
            d = mm.get(key, {})
            return ModelTier(
                name=d.get("name", defaults["name"]),
                temperature=d.get("temperature", defaults["temperature"]),
                max_tokens=d.get("max_tokens", defaults["max_tokens"]),
            )

        fast_defaults = {"name": "qwen3.6-flash", "temperature": 0.0, "max_tokens": 2048}
        std_defaults = {"name": "qwen3.6-plus", "temperature": 0.0, "max_tokens": 4096}
        reason_defaults = {"name": "qwen3.6-plus", "temperature": 0.0, "max_tokens": 4096}

        routing = mm.get("stage_routing", {})

        return cls(
            fast=_tier("fast", fast_defaults),
            standard=_tier("standard", std_defaults),
            reasoning=_tier("reasoning", reason_defaults),
            stage_routing={
                "rerank":              routing.get("rerank", "fast"),
                "extract_facts":       routing.get("extract_facts", "fast"),
                "compress":            routing.get("compress", "fast"),
                "self_check":          routing.get("self_check", "fast"),
                "consolidate":         routing.get("consolidate", "fast"),
                "doc_summary":         routing.get("doc_summary", "fast"),
                "option_judge_easy":   routing.get("option_judge_easy", "fast"),
                "option_judge_medium": routing.get("option_judge_medium", "standard"),
                "option_judge_hard":   routing.get("option_judge_hard", "reasoning"),
                "verify":              routing.get("verify", "standard"),
                "consistency":         routing.get("consistency", "fast"),
            },
        )


# ============================================================================
# Model Router
# ============================================================================

class ModelRouter:
    """Routes pipeline tasks to the appropriate Qwen model.

    Usage:
        router = ModelRouter(config)
        model_name = router.get_model("option_judge", difficulty="hard")
        # → "qwen3.6-plus" with temperature=0.0, max_tokens=4096
    """

    def __init__(self, matrix: ModelMatrixConfig | None = None):
        self._matrix = matrix or ModelMatrixConfig()

    @property
    def matrix(self) -> ModelMatrixConfig:
        return self._matrix

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_model(self, stage: str, difficulty: str = "medium", domain: str = "") -> str:
        """Get the model name for a given pipeline stage and difficulty.

        Args:
            stage: Pipeline stage name (e.g., "option_judge", "verify").
            difficulty: Question difficulty ("easy", "medium", "hard").
            domain: Optional domain for domain-aware routing.

        Returns:
            Model name string (e.g., "qwen3.6-flash").
        """
        tier = self._get_tier(stage, difficulty, domain)
        return self._tier_to_model(tier).name

    def get_temperature(self, stage: str, difficulty: str = "medium", domain: str = "") -> float:
        """Get the temperature for a given stage."""
        tier = self._get_tier(stage, difficulty, domain)
        return self._tier_to_model(tier).temperature

    def get_max_tokens(self, stage: str, difficulty: str = "medium", domain: str = "") -> int:
        """Get the max_tokens for a given stage."""
        tier = self._get_tier(stage, difficulty, domain)
        return self._tier_to_model(tier).max_tokens

    def get_chat_kwargs(self, stage: str, difficulty: str = "medium",
                        domain: str = "", **overrides) -> dict[str, Any]:
        """Get full kwargs dict for qwen_client.chat().

        Usage:
            kwargs = router.get_chat_kwargs("verify")
            result = qwen_client.chat(messages, **kwargs)
        """
        tier = self._get_tier(stage, difficulty, domain)
        t = self._tier_to_model(tier)
        kwargs: dict[str, Any] = {
            "model": t.name,
            "temperature": t.temperature,
            "max_tokens": t.max_tokens,
        }
        kwargs.update(overrides)
        return kwargs

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _get_tier(self, stage: str, difficulty: str, domain: str = "") -> str:
        """Map stage + difficulty → model tier name.

        Domain-aware overrides:
        - regulatory hard → always reasoning (precise clause matching)
        - insurance hard → reasoning (calculation-heavy)
        - research easy/medium → fast (shorter reports)
        """
        if stage == "option_judge":
            # Domain-specific overrides
            if domain == "regulatory" and difficulty == "hard":
                return "reasoning"
            if domain == "insurance" and difficulty == "hard":
                return "reasoning"
            if domain == "research" and difficulty in ("easy", "medium"):
                return "fast"
            key = f"option_judge_{difficulty}"
            return self._matrix.stage_routing.get(key, "standard")

        return self._matrix.stage_routing.get(stage, "fast")

    def _tier_to_model(self, tier: str) -> ModelTier:
        """Map tier name → ModelTier."""
        if tier == "fast":
            return self._matrix.fast
        elif tier == "reasoning":
            return self._matrix.reasoning
        else:
            return self._matrix.standard


import threading

# ============================================================================
# Singleton (thread-safe double-checked locking)
# ============================================================================

_router: ModelRouter | None = None
_router_lock = threading.Lock()


def get_model_router(config: dict[str, Any] | None = None) -> ModelRouter:
    """Get or create the global ModelRouter singleton (thread-safe)."""
    global _router
    if _router is None:
        with _router_lock:
            if _router is None:
                if config:
                    matrix = ModelMatrixConfig.from_yaml(config)
                    _router = ModelRouter(matrix)
                else:
                    _router = ModelRouter()
    return _router


def init_model_router(config: dict[str, Any]) -> ModelRouter:
    """Initialize the global ModelRouter from YAML config (thread-safe)."""
    global _router
    matrix = ModelMatrixConfig.from_yaml(config)
    with _router_lock:
        _router = ModelRouter(matrix)
    return _router


def reset_model_router() -> None:
    """Reset the singleton (useful for testing)."""
    global _router
    with _router_lock:
        _router = None
