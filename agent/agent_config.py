from __future__ import annotations

"""Centralized Agent Configuration V3 — Simplified for 7-step pipeline.

Aggregates settings for domain reasoning, memory management, context
optimization, RAG retrieval (with two-stage reranking), and answer
post-processing.
"""

from dataclasses import dataclass, field
from typing import Any


# ============================================================================
# Reasoning Configuration
# ============================================================================

@dataclass
class ReasoningConfig:
    """Single-call domain reasoning settings."""
    option_judge_max_tokens: int = 4096
    reasoning_steps: int = 4              # Facts → Judge → Score → Synthesize
    enable_self_consistency: bool = True  # For hard questions
    self_consistency_paths: int = 2       # Number of reasoning paths
    fallback_to_single_pass: bool = True


# ============================================================================
# Memory Configuration
# ============================================================================

@dataclass
class MemoryConfig:
    """Memory system settings (simplified for 7-step pipeline)."""
    # Doc memory
    doc_cache_size: int = 64
    doc_summary_enabled: bool = True
    doc_knowledge_ttl: int = 10

    # Chunk memory
    chunk_cache_size: int = 256
    semantic_fingerprint: bool = True

    # Fact extraction (rule-based only, no Qwen extraction)
    regex_extraction: bool = True
    table_cell_parsing: bool = True

    # Working memory
    working_memory_enabled: bool = True
    save_reasoning_chain: bool = True

    # Session consolidation
    consolidation_enabled: bool = True
    consolidation_interval: int = 5       # Increased from 3 (fewer API calls)
    consolidation_max_tokens: int = 500


# ============================================================================
# Context Configuration
# ============================================================================

@dataclass
class ContextConfig:
    """Context window efficiency settings."""
    hierarchical_evidence: bool = True
    density_sorting: bool = True
    smart_truncation: bool = True
    chunk_merge_threshold: int = 2000
    max_evidence_items: int = 20
    preserve_table_rows: bool = True

    density_weights: dict[str, float] = field(default_factory=lambda: {
        "numeric": 3.0,
        "entity": 2.0,
        "keyword": 1.0,
    })


# ============================================================================
# RAG Retrieval Configuration (UPDATED for two-stage)
# ============================================================================

@dataclass
class RAGConfig:
    """Two-stage retrieval settings."""
    # Stage 1: BM25 broad recall
    broad_recall_top_k: int = 30           # Candidates per sub-query
    multi_path_rrf_k: int = 60             # RRF fusion constant

    # Stage 2: Qwen reranking
    rerank_enabled: bool = True            # Always rerank (was conditional)
    rerank_batch_size: int = 10            # Chunks per scoring batch
    rerank_top_k: int = 12                 # Final top chunks after rerank
    rerank_model: str = "fast"             # Use flash for cost efficiency

    # Coverage
    min_chunks_per_option: int = 2         # Minimum coverage per option
    max_gap_iterations: int = 2            # Max gap-filling rounds
    coverage_threshold: float = 0.5        # Per-option coverage threshold

    # Query optimization
    query_decomposition: bool = True
    query_expansion: bool = True
    expansion_method: str = "rule"


# ============================================================================
# Post-processing Configuration
# ============================================================================

@dataclass
class PostProcessConfig:
    """Rule-based answer post-processing settings."""
    format_validation: bool = True
    consistency_check: bool = True
    traceability_check: bool = True
    confidence_scoring: bool = True

    min_confidence_threshold: float = 0.65
    min_evidence_per_option: int = 1
    auto_correct_format: bool = True


# ============================================================================
# Master Agent Config
# ============================================================================

@dataclass
class AgentConfig:
    """Master configuration for V3 simplified pipeline."""
    reasoning: ReasoningConfig = field(default_factory=ReasoningConfig)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    context: ContextConfig = field(default_factory=ContextConfig)
    rag: RAGConfig = field(default_factory=RAGConfig)
    postprocess: PostProcessConfig = field(default_factory=PostProcessConfig)

    # Feature flags
    enable_domain_reasoning: bool = True
    enable_two_stage_retrieval: bool = True
    enable_structured_evidence: bool = True
    enable_self_consistency: bool = True
    enable_postprocessing: bool = True
    enable_consolidation: bool = True

    @classmethod
    def from_yaml_config(cls, yaml_config: dict[str, Any]) -> "AgentConfig":
        """Build AgentConfig from YAML config with defaults."""
        reasoning_yaml = yaml_config.get("reasoning", {})
        mem_yaml = yaml_config.get("memory", {})
        ctx_yaml = yaml_config.get("context", {})
        rag_yaml = yaml_config.get("retrieval", {})
        pp_yaml = yaml_config.get("postprocess", {})

        reasoning = ReasoningConfig(
            option_judge_max_tokens=reasoning_yaml.get("option_judge_max_tokens", 4096),
            enable_self_consistency=reasoning_yaml.get("self_consistency", True),
            self_consistency_paths=reasoning_yaml.get("self_consistency_paths", 2),
        )

        memory = MemoryConfig(
            doc_cache_size=mem_yaml.get("doc_cache_size", 64),
            chunk_cache_size=mem_yaml.get("chunk_cache_size", 256),
            doc_summary_enabled=mem_yaml.get("doc_summary_enabled", True),
            consolidation_enabled=mem_yaml.get("consolidation_enabled", True),
            consolidation_interval=mem_yaml.get("consolidation_interval", 5),
            consolidation_max_tokens=mem_yaml.get("consolidation_max_tokens", 500),
        )

        context = ContextConfig(
            hierarchical_evidence=ctx_yaml.get("hierarchical_evidence", True),
            density_sorting=ctx_yaml.get("density_sorting", True),
            max_evidence_items=ctx_yaml.get("max_evidence_items", 20),
        )

        rag = RAGConfig(
            broad_recall_top_k=rag_yaml.get("broad_recall_top_k", 30),
            rerank_enabled=rag_yaml.get("rerank_enabled", True),
            rerank_batch_size=rag_yaml.get("rerank_batch_size", 10),
            rerank_top_k=rag_yaml.get("rerank_top_k", 12),
            rerank_model=rag_yaml.get("rerank_model", "fast"),
            min_chunks_per_option=rag_yaml.get("min_chunks_per_option", 2),
        )

        postprocess = PostProcessConfig(
            format_validation=pp_yaml.get("format_validation", True),
            consistency_check=pp_yaml.get("consistency_check", True),
            traceability_check=pp_yaml.get("traceability_check", True),
        )

        return cls(
            reasoning=reasoning,
            memory=memory,
            context=context,
            rag=rag,
            postprocess=postprocess,
        )


import threading as _threading

_agent_config: AgentConfig | None = None
_agent_config_lock = _threading.Lock()


def get_agent_config() -> AgentConfig:
    """Get the global AgentConfig singleton (thread-safe)."""
    global _agent_config
    if _agent_config is None:
        with _agent_config_lock:
            if _agent_config is None:
                _agent_config = AgentConfig()
    return _agent_config


def init_agent_config(yaml_config: dict[str, Any]) -> AgentConfig:
    """Initialize the global AgentConfig from YAML config."""
    global _agent_config
    with _agent_config_lock:
        _agent_config = AgentConfig.from_yaml_config(yaml_config)
    return _agent_config


def reset_agent_config() -> None:
    """Reset the singleton."""
    global _agent_config
    with _agent_config_lock:
        _agent_config = None
