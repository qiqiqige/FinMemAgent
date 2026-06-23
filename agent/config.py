from __future__ import annotations

"""Configuration loader — reads YAML config files and merges with defaults."""

from pathlib import Path
from typing import Any

import yaml


# Sensible defaults used when config files are missing
_DEFAULTS: dict[str, Any] = {
    "model": {
        "name": "qwen3.6-plus",        # Qwen3.6-Plus (default for reasoning)
        "fast_name": "qwen3.6-flash",  # Qwen3.6-Flash (for scoring/reranking)
        "temperature": 0.0,
        "max_tokens": 4096,
        "max_retries": 3,
        "timeout": 120,
        "cache_enabled": True,
    },
    "api": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "api_key_env": "DASHSCOPE_API_KEY",
    },
    "preprocessing": {
        "chunk_min_chars": 300,
        "chunk_max_chars": 1200,
        "use_mineru": False,
        "use_docling": False,
        "fallback_parser": "pymupdf",
    },
    "indexing": {
        "fts5_tokenizer": "unicode61",
        "bm25_k1": 1.2,
        "bm25_b": 0.75,
        "max_terms": 24,
    },
    "retrieval": {
        "top_k": 12,
        "max_chunks_per_option": 4,
        "proximity_expand": 1,
    },
    "memory": {
        "doc_cache_size": 32,
        "chunk_cache_size": 256,
        "dedup_threshold": 0.8,
        "compression_enabled": True,
    },
    "reasoning": {
        "confidence_threshold": 0.72,
        "max_self_check_retries": 1,
        "calculator_enabled": True,
        "verifier_enabled": True,
        "self_check_enabled": True,
    },
    "budget": {
        "total_budget": 5_000_000,
        "difficulty_weights": {
            "cross_doc": 0.25,
            "has_calculation": 0.20,
            "option_length": 0.15,
            "has_negative": 0.15,
            "domain_complexity": 0.25,
        },
        "thresholds": {"hard": 0.7, "medium": 0.4},
    },
    "paths": {
        "processed_data": "processed_data",
        "index_store": "index_store",
        "outputs": "outputs",
        "logs": "logs",
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override into base."""
    merged = dict(base)
    for k, v in override.items():
        if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


def load_config(*paths: str | Path) -> dict[str, Any]:
    """Load configuration from one or more YAML files.

    Later files override earlier ones. Missing files are skipped silently.
    """
    config = dict(_DEFAULTS)
    for p in paths:
        path = Path(p)
        if path.exists() and path.is_file():
            with open(path, "r", encoding="utf-8") as fh:
                override = yaml.safe_load(fh) or {}
            config = _deep_merge(config, override)
    return config
