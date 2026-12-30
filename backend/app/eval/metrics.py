from __future__ import annotations


def retrieval_recall(retrieved_doc_ids: list[str], gold_doc_ids: list[str]) -> float:
    gold = set(gold_doc_ids)
    if not gold:
        return 1.0
    return len(gold.intersection(retrieved_doc_ids)) / len(gold)


def citation_precision(citations: list[dict], supported_citation_ids: set[str]) -> float:
    if not citations:
        return 0.0
    cited = {str(item.get("evidence_id", item.get("locator", ""))) for item in citations}
    return len(cited.intersection(supported_citation_ids)) / len(cited)


def unsupported_claim_rate(claims: list[dict]) -> float:
    if not claims:
        return 0.0
    unsupported = sum(1 for claim in claims if not claim.get("supported", False))
    return unsupported / len(claims)


def token_efficiency(correct: bool, total_tokens: int, target_tokens: int = 4000) -> float:
    if total_tokens <= 0:
        return 0.0
    accuracy = 1.0 if correct else 0.0
    cost_factor = min(1.0, target_tokens / total_tokens)
    return accuracy * cost_factor
