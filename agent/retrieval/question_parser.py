from __future__ import annotations

"""Question parser — extracts structured query plan from raw question."""

from typing import Any

from agent.schemas import QueryPlan, QuestionRecord
from agent.text_utils import extract_clause_refs, extract_entities, extract_metrics


# Domain-specific search weights for multi-path fusion
DOMAIN_SEARCH_WEIGHTS: dict[str, dict[str, float]] = {
    "regulatory":          {"fts": 0.30, "clause": 0.45, "table": 0.05, "entity": 0.15, "numeric": 0.05},
    "insurance":           {"fts": 0.30, "clause": 0.35, "table": 0.15, "entity": 0.15, "numeric": 0.05},
    "financial_reports":   {"fts": 0.25, "clause": 0.05, "table": 0.40, "entity": 0.20, "numeric": 0.10},
    "financial_contracts": {"fts": 0.30, "clause": 0.20, "table": 0.20, "entity": 0.25, "numeric": 0.05},
    "research":            {"fts": 0.35, "clause": 0.05, "table": 0.20, "entity": 0.30, "numeric": 0.10},
}


def get_domain_search_weights(domain: str) -> dict[str, float]:
    """Return the search-path weight vector for a given domain.

    Uses retrieval_priority from domain_playbooks to dynamically adjust weights.
    Falls back to static weights if playbooks unavailable.
    """
    try:
        from agent.reasoning.domain_playbooks import get_retrieval_priority
        priority = get_retrieval_priority(domain)
        # Map retrieval priorities to weights:
        # Priority order determines weight distribution
        # e.g. ["clause_index", "fts", "obligation_terms"] for regulatory
        #      ["table_cells", "metric_values", "fts"] for financial_reports
        weights = {"fts": 0.25, "clause": 0.15, "table": 0.15, "entity": 0.15, "numeric": 0.10}
        # Boost weights based on priority order
        priority_map = {
            "clause_index": "clause",
            "fts": "fts",
            "table_index": "table",
            "table_cells": "table",
            "entity_index": "entity",
            "metric_values": "numeric",
            "formula_patterns": "numeric",
            "obligation_terms": "clause",
        }
        priority_boost = [0.45, 0.30, 0.20, 0.15, 0.10]
        for i, p in enumerate(priority[:5]):
            mapped = priority_map.get(p)
            if mapped and i < len(priority_boost):
                weights[mapped] = max(weights[mapped], priority_boost[i])
        # Normalize to sum to 1.0
        total = sum(weights.values())
        return {k: v / total for k, v in weights.items()}
    except ImportError:
        pass

    return DOMAIN_SEARCH_WEIGHTS.get(domain, DOMAIN_SEARCH_WEIGHTS["financial_reports"])


def parse_question(q: QuestionRecord) -> QueryPlan:
    """Parse a question into a structured query plan.

    Uses rule-based entity/clause/metric extraction. Optionally enhanced
    by Qwen for complex questions.
    """
    # Full text to analyze
    full_text = q.question
    for letter, opt_text in q.options.items():
        full_text += f" {opt_text}"

    plan = QueryPlan(
        main_query=q.question,
        domain=q.domain,
        doc_ids=list(q.doc_ids) if q.doc_ids else [],
    )

    # Extract entities
    entities = extract_entities(full_text)
    plan.entities = [e["name"] for e in entities if e["type"] in ("company", "regulation")][:10]

    # Extract metrics
    plan.metrics = extract_metrics(full_text)[:8]

    # Merge domain-specific common metrics from playbooks for keyword expansion
    try:
        from agent.reasoning.domain_playbooks import get_common_metrics
        domain_metrics = get_common_metrics(q.domain)
        for dm in domain_metrics:
            # Check if metric appears in question/options text
            if dm in full_text and dm not in plan.metrics:
                plan.metrics.append(dm)
        # Also add metrics as keywords for retrieval
        for dm in domain_metrics:
            if dm in full_text and dm not in plan.keywords:
                plan.keywords.append(dm)
    except ImportError:
        pass

    # Extract clause references
    plan.clause_refs = extract_clause_refs(full_text)[:10]

    # Extract years
    import re
    years = [int(m) for m in re.findall(r"\b(20[0-2]\d)\b", full_text)]
    plan.years = sorted(set(years))

    # Build per-option queries
    for letter, opt_text in q.options.items():
        plan.option_queries[letter] = f"{q.question} {opt_text}"

    # Keywords from question
    from agent.text_utils import tokenize
    plan.keywords = tokenize(q.question)

    return plan


def parse_question_with_qwen(
    q: QuestionRecord,
    qwen_client: Any,
) -> QueryPlan:
    """Enhanced question parsing using Qwen for better entity/metric extraction.

    Only used for complex questions where rule-based extraction may miss
    implicit entities or financial jargon.
    """
    plan = parse_question(q)
    if not qwen_client.available():
        return plan

    import json
    messages = [
        {"role": "system", "content": (
            "你是金融问答查询规划器。从题目中提取检索关键要素。"
            "输出JSON: {\"entities\":[],\"metrics\":[],\"clause_refs\":[],\"years\":[],\"keywords\":[]}"
            "只输出JSON，不要Markdown。"
        )},
        {"role": "user", "content": json.dumps({
            "question": q.question,
            "options": q.options,
            "domain": q.domain,
        }, ensure_ascii=False)},
    ]

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="extract_facts", difficulty="medium",
        )
        # Merge Qwen-extracted fields with rule-based plan
        if data.get("entities"):
            for e in data["entities"]:
                if isinstance(e, str) and e not in plan.entities:
                    plan.entities.append(e)
        if data.get("metrics"):
            for m in data["metrics"]:
                if isinstance(m, str) and m not in plan.metrics:
                    plan.metrics.append(m)
        if data.get("clause_refs"):
            for c in data["clause_refs"]:
                c_str = str(c)
                if c_str not in plan.clause_refs:
                    plan.clause_refs.append(c_str)
        if data.get("keywords"):
            for kw in data["keywords"]:
                if isinstance(kw, str) and kw not in plan.keywords:
                    plan.keywords.append(kw)
    except Exception:
        pass

    return plan


def decompose_question(
    q: QuestionRecord,
    qwen_client: Any | None = None,
) -> list[str]:
    """Decompose a complex question into independent sub-queries.

    For cross-document comparison questions, generates per-document queries.
    For calculation questions, generates queries for each needed value.
    """
    if not qwen_client or not qwen_client.available():
        return _rule_decompose(q)

    import json
    from agent.reasoning.prompts.query_rewriter_v2 import QUERY_DECOMPOSE_SYSTEM

    messages = [
        {"role": "system", "content": QUERY_DECOMPOSE_SYSTEM},
        {"role": "user", "content": json.dumps({
            "question": q.question,
            "options": q.options,
            "domain": q.domain,
        }, ensure_ascii=False)},
    ]

    try:
        data = qwen_client.chat_json_for_stage(
            messages, stage="extract_facts", difficulty="medium",
        )
        return data.get("sub_queries", [q.question])
    except Exception:
        return _rule_decompose(q)


def _rule_decompose(q: QuestionRecord) -> list[str]:
    """Rule-based question decomposition (no Qwen call)."""
    queries = [q.question]
    import re
    entities = []
    for opt_text in q.options.values():
        found = re.findall(r'([A-Z]公司|[一-鿿]{2,6}(?:公司|集团))', opt_text)
        entities.extend(found)
    years = re.findall(r'(20[0-2]\d)年', q.question)
    if entities and len(entities) >= 2:
        for entity in entities[:3]:
            for year in years[:2]:
                queries.append(f"{entity} {year}年")
    calc_keywords = ["计算", "比例", "金额", "同比", "占比", "增长", "增长率"]
    if any(kw in q.question for kw in calc_keywords):
        from agent.text_utils import extract_metrics
        metrics = extract_metrics(q.question)
        for metric in metrics[:3]:
            queries.append(f"{metric}")
    return list(set(queries))


def expand_query_terms(
    query: str,
    domain: str,
    use_qwen: bool = False,
    qwen_client: Any | None = None,
) -> list[str]:
    """Expand query with domain-specific synonyms and related terms."""
    from agent.reasoning.prompts.query_rewriter_v2 import expand_query_rule_based
    variants = expand_query_rule_based(query, domain)
    if use_qwen and qwen_client and qwen_client.available():
        import json
        from agent.reasoning.prompts.query_rewriter_v2 import QUERY_EXPAND_SYSTEM
        try:
            messages = [
                {"role": "system", "content": QUERY_EXPAND_SYSTEM},
                {"role": "user", "content": json.dumps({
                    "query": query, "domain": domain,
                }, ensure_ascii=False)},
            ]
            data = qwen_client.chat_json_for_stage(
                messages, stage="extract_facts", difficulty="medium",
            )
            variants.extend(data.get("expanded_terms", []))
        except Exception:
            pass
    return list(set(variants))
