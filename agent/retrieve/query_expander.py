"""查询多变量生成模块 — 对选项文本生成多个变体查询，提升BM25对领域术语的召回率。

为每个选项生成3-4个变体查询（原文、同义词、关键词、否定探测），
并通过RRF加权融合各变体的检索结果。纯确定性逻辑，零LLM token消耗。
"""

from __future__ import annotations

from agent.data.domain_synonyms import expand_query_with_synonyms
from agent.retrieve.fusion import reciprocal_rank_fusion
from agent.schemas import RetrievalResult

# RRF融合的变体权重
VARIANT_WEIGHTS: dict[str, float] = {
    "original": 1.0,
    "synonym": 0.85,
    "keyword": 0.7,
    "negation": 0.6,
}


def generate_query_variants(
    option_text: str,
    domain: str = "",
    question_text: str = "",
    max_variants: int = 4,
) -> list[tuple[str, str, float]]:
    """Generate variant queries for a single option.

    Args:
        option_text: The option statement being verified.
        domain: Domain key (e.g. "financial_contracts").
        question_text: The main question text (used for context in original query).
        max_variants: Maximum number of variant queries to return.

    Returns:
        List of (query_string, variant_type, weight) tuples.
        variant_type is one of: "original", "synonym", "keyword", "negation".
    """
    variants: list[tuple[str, str, float]] = []

    # 1. 原始查询：问题上下文 + 选项文本
    ctx = question_text[:120] if question_text else ""
    original = f"{ctx} {option_text}".strip()
    variants.append((original, "original", VARIANT_WEIGHTS["original"]))

    # 2. 同义词扩展查询
    if domain:
        synonym_queries = expand_query_with_synonyms(option_text, domain, max_expansions=2)
        for sq in synonym_queries[:2]:
            variants.append((f"{ctx} {sq}".strip(), "synonym", VARIANT_WEIGHTS["synonym"]))

    # 3. 关键词聚焦查询：提取关键实体、数字、日期
    import re
    keywords: list[str] = []
    # 实体名称
    entities = re.findall(r"[一-鿿]{2,}(?:公司|银行|保险|基金|证券|集团|企业|机构|有限|股份)", option_text)
    keywords.extend(entities[:3])
    # 数字
    numbers = re.findall(r"\d+(?:\.\d+)?\s*(?:亿|万|千|百)?\s*(?:元|%|年|月|日|份|条)", option_text)
    keywords.extend(numbers[:3])
    # 日期
    dates = re.findall(r"20\d{2}\s*年(?:度|末|初)?", option_text)
    keywords.extend(dates[:2])
    if keywords:
        kw_query = " ".join(keywords[:5])
        variants.append((kw_query, "keyword", VARIANT_WEIGHTS["keyword"]))

    # 4. 否定探测：选项 + 反向证据词
    neg_terms = ["不", "未", "无", "除外", "例外"]
    # 仅在选项不包含否定词时添加否定变体
    if not any(t in option_text for t in neg_terms):
        neg_query = f"{option_text[:80]} {' '.join(neg_terms)}"
        variants.append((neg_query, "negation", VARIANT_WEIGHTS["negation"]))

    return variants[:max_variants]


def multi_variant_retrieve(
    index,
    option_text: str,
    domain: str = "",
    question_text: str = "",
    filter_doc_ids: set[str] | None = None,
    top_k: int = 8,
) -> list[RetrievalResult]:
    """Run multi-variant BM25 retrieval and RRF-fuse results.

    Each variant query runs independently against the BM25 index.
    Results from all variants are fused with Reciprocal Rank Fusion,
    weighting each variant type by its reliability.

    Args:
        index: BM25SearchIndex instance.
        option_text: The option being verified.
        domain: Domain key.
        question_text: Main question text.
        filter_doc_ids: Optional doc_id filter set.
        top_k: Number of top results to return after fusion.

    Returns:
        RRF-fused, weighted-ranked RetrievalResult list.
    """
    variants = generate_query_variants(option_text, domain, question_text)

    ranked_lists: list[list[RetrievalResult]] = []
    for query, vtype, weight in variants:
        results = index.search(
            query=query,
            top_k=top_k,
            filter_doc_ids=filter_doc_ids,
            source=f"v16_{vtype}",
        )
        # 将变体权重应用到各BM25分数
        for r in results:
            r.score = r.score * weight
            r.metadata["query_variant"] = vtype
        ranked_lists.append(results)

    # RRF融合所有变体的检索结果
    fused = reciprocal_rank_fusion(ranked_lists, top_k=top_k)
    return fused
