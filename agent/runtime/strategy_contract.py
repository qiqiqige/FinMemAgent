"""运行时策略名称白名单，在启动阶段拦截无效配置。"""

from __future__ import annotations

LIVE_RUNTIME_STRATEGIES = {
    "doc_first_bm25f_expansion",
    "logicrag_agent",
    "logicrag_qwen_rrf",
}


def validate_runtime_strategy(name: str) -> str:
    """校验策略名是否在受支持列表中，不容忍拼写错误静默退化。"""
    if name not in LIVE_RUNTIME_STRATEGIES:
        raise ValueError(f"Unsupported runtime strategy: {name}")
    return name
