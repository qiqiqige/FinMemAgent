from __future__ import annotations

"""Hallucination Detector — NLI-based verification of answer claims.

Uses Natural Language Inference to check whether each judgment's cited
evidence actually supports the claim. Flags unsupported claims as
potential hallucinations.

Industry reference: RAGAS Faithfulness metric, FactCC, SummaC.
"""

from typing import Any


class HallucinationDetector:
    """Detect hallucinated claims in agent judgments.

    For each judgment that cites evidence IDs:
    1. Extract the claim from the judgment's reason field
    2. Extract the cited evidence text
    3. Verify: does the evidence actually support the claim?
    4. Flag as hallucination if evidence contradicts or doesn't mention the claim
    """

    def __init__(self, qwen_client: Any = None):
        """Initialize with optional Qwen client for deep NLI verification.

        Args:
            qwen_client: QwenClient for LLM-based NLI. If None, only
                         rule-based checks are used.
        """
        self._qwen = qwen_client

    def check_judgment(
        self,
        judgment: dict[str, Any],
        evidence_map: dict[str, str],  # evidence_id -> text
    ) -> dict[str, Any]:
        """Check a single judgment for hallucination.

        Args:
            judgment: {option, verdict, confidence, evidence_ids, reason, ...}
            evidence_map: {evidence_id: evidence_text}

        Returns:
            {is_hallucination, evidence_match_score, issues, ...}
        """
        evidence_ids = judgment.get("evidence_ids", [])
        reason = judgment.get("reason", "")
        verdict = judgment.get("verdict", "unknown")

        # No evidence cited — can't verify, flag as potential hallucination
        if not evidence_ids:
            return {
                "is_hallucination": verdict == "true",  # True without evidence is suspicious
                "evidence_match_score": 0.0,
                "issues": ["no_evidence_cited"],
            }

        # Collect cited evidence text
        cited_texts = []
        for eid in evidence_ids:
            text = evidence_map.get(str(eid), "")
            if text:
                cited_texts.append(text)

        if not cited_texts:
            return {
                "is_hallucination": True,
                "evidence_match_score": 0.0,
                "issues": ["cited_evidence_not_found"],
            }

        combined_evidence = "\n".join(cited_texts)

        # Rule-based check: keyword overlap between reason and evidence
        rule_score = self._rule_based_match(reason, combined_evidence)

        # If rule score is very low, it's likely hallucination
        if rule_score < 0.1:
            return {
                "is_hallucination": True,
                "evidence_match_score": rule_score,
                "issues": ["very_low_keyword_overlap"],
            }

        # If Qwen is available, do deep NLI check
        if self._qwen and self._qwen.available():
            nli_result = self._qwen_nli(reason, combined_evidence)
            is_hallu = nli_result.get("entailment", "neutral") == "contradiction"
            return {
                "is_hallucination": is_hallu,
                "evidence_match_score": rule_score,
                "nli_result": nli_result,
                "issues": nli_result.get("issues", []),
            }

        # Rule-based: moderate overlap, consider borderline
        return {
            "is_hallucination": rule_score < 0.2,
            "evidence_match_score": rule_score,
            "issues": [] if rule_score >= 0.2 else ["low_keyword_overlap"],
        }

    def check_question_result(
        self,
        result: dict[str, Any],
        evidence_map: dict[str, str],
    ) -> dict[str, Any]:
        """Check all judgments in a question result.

        Args:
            result: {qid, answer, judgments: [{...}], ...}
            evidence_map: {evidence_id: evidence_text}

        Returns:
            {qid, hallucination_count, total_judgments, details: [...]}
        """
        judgments = result.get("judgments", [])
        details = []
        hallu_count = 0

        for j in judgments:
            check = self.check_judgment(j, evidence_map)
            details.append(check)
            if check["is_hallucination"]:
                hallu_count += 1

        return {
            "qid": result.get("qid", ""),
            "hallucination_count": hallu_count,
            "total_judgments": len(judgments),
            "hallucination_rate": hallu_count / max(len(judgments), 1),
            "details": details,
        }

    def check_batch(
        self,
        results: list[dict[str, Any]],
        evidence_texts: dict[str, str],  # qid -> formatted evidence text
    ) -> dict[str, list[bool]]:
        """Check a batch of question results.

        Returns:
            {qid: [is_hallucination per judgment]}
        """
        flags: dict[str, list[bool]] = {}
        for r in results:
            qid = r.get("qid", "")
            # Build evidence map from the evidence text
            ev_text = evidence_texts.get(qid, "")
            ev_map = self._parse_evidence_map(ev_text)
            check = self.check_question_result(r, ev_map)
            flags[qid] = [d["is_hallucination"] for d in check["details"]]
        return flags

    # ------------------------------------------------------------------
    # Rule-based matching
    # ------------------------------------------------------------------

    @staticmethod
    def _rule_based_match(claim: str, evidence: str) -> float:
        """Compute keyword overlap score between claim and evidence."""
        if not claim or not evidence:
            return 0.0

        # Extract significant keywords from claim (>1 char Chinese, >2 char English)
        import re
        claim_words = set(re.findall(r'[一-鿿]{2,}|[a-zA-Z]{3,}|\d+\.?\d*', claim))
        ev_words = set(re.findall(r'[一-鿿]{2,}|[a-zA-Z]{3,}|\d+\.?\d*', evidence))

        if not claim_words:
            return 1.0  # Can't assess, assume OK

        overlap = claim_words & ev_words
        return len(overlap) / len(claim_words)

    @staticmethod
    def _parse_evidence_map(evidence_text: str) -> dict[str, str]:
        """Parse formatted evidence text into {E1: text, E2: text, ...}."""
        import re
        ev_map = {}
        # Split on [Ex] markers
        parts = re.split(r'\[E(\d+)\]', evidence_text)
        for i in range(1, len(parts), 2):
            eid = f"E{parts[i]}"
            text = parts[i + 1] if i + 1 < len(parts) else ""
            # Clean up: remove density markers and whitespace
            text = re.sub(r'\(密度:\d+\)', '', text).strip()
            ev_map[eid] = text
            ev_map[parts[i]] = text  # Also map numeric ID
        return ev_map

    # ------------------------------------------------------------------
    # Qwen-based NLI
    # ------------------------------------------------------------------

    def _qwen_nli(self, claim: str, evidence: str) -> dict[str, Any]:
        """Use Qwen for natural language inference.

        Determines if evidence supports, contradicts, or is neutral to the claim.
        """
        if not self._qwen or not self._qwen.available():
            return {"entailment": "neutral", "issues": []}

        import json

        messages = [
            {"role": "system", "content": (
                "你是金融文本事实核查器。判断证据是否支持给定的声明。"
                "输出JSON: {\"entailment\": \"support|contradiction|neutral\", "
                "\"explanation\": \"一句话说明原因\", \"issues\": []}"
                "只输出JSON。"
            )},
            {"role": "user", "content": json.dumps({
                "claim": claim,
                "evidence": evidence[:1000],
            }, ensure_ascii=False)},
        ]

        try:
            data = self._qwen.chat_json(messages)
            return data
        except Exception:
            return {"entailment": "neutral", "issues": ["nli_check_failed"]}


def detect_hallucinations(
    results: list[dict[str, Any]],
    evidence_texts: dict[str, str],
    qwen_client: Any = None,
) -> dict[str, list[bool]]:
    """Convenience function: detect hallucinations in a batch of results.

    Args:
        results: List of question result dicts.
        evidence_texts: {qid: formatted evidence text}.
        qwen_client: Optional Qwen client for deep NLI.

    Returns:
        {qid: [is_hallucination per judgment]}
    """
    detector = HallucinationDetector(qwen_client)
    return detector.check_batch(results, evidence_texts)
