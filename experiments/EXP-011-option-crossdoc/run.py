from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FIXTURE = ROOT / "data" / "smoke_input.json"
RESULT = ROOT / "results" / "smoke-report.json"


class SmokeHybrid:
    def __init__(self, fail_vector: bool = False) -> None:
        self.fail_vector = fail_vector
        self.last_trace = {"fallbacks": []}

    def search(self, query: str, *, options=None, **kwargs):
        option_key = next(iter(options or {"A": ""}))
        self.last_trace = {"fallbacks": ["vector_unavailable"] if self.fail_vector else []}
        if option_key == "C":
            return []
        shared = {
            "evidence_id": "shared:e1",
            "doc_id": "doc-shared",
            "page": 3,
            "text": "共同定义",
            "support_score": 0.7,
            "citation": {"page": 3},
        }
        specific = {
            "evidence_id": f"{option_key}:e1",
            "doc_id": "doc-a" if option_key == "A" else "doc-b",
            "page": 1 if option_key == "A" else 2,
            "text": "营业收入增长" if option_key == "A" else "净利润增长",
            "support_score": 0.9,
            "metadata": {"company_name": "甲公司", "fiscal_year": "2025"},
            "citation": {"page": 1 if option_key == "A" else 2},
        }
        return [specific, shared]


def main() -> int:
    from backend.app.retrieval.option_retrieval_service import OptionRetrievalService
    from backend.app.retrieval.entity_scope_contracts import ScopeQuery
    from backend.app.retrieval.scope_guard import ScopeGuard

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    hybrid = SmokeHybrid()
    service = OptionRetrievalService(hybrid=hybrid, scope_guard=ScopeGuard(allow_unknown=True), top_k=4)
    scope_queries = {
        key: ScopeQuery(raw_query=fixture["question"], required={"company_name": "甲公司", "fiscal_year": "2025"}, allow_unknown=True)
        for key in fixture["options"]
    }
    latencies = []
    report = {}
    for _ in range(20):
        started = time.perf_counter()
        report = service.retrieve(fixture, fixture["options"], doc_ids=fixture["doc_ids"], scope_queries=scope_queries)
        latencies.append((time.perf_counter() - started) * 1000)
    evidence = report.get("evidence", [])
    metrics = dict(report.get("metrics") or {})
    metrics["p95_option_latency_ms"] = round(sorted(latencies)[max(0, int(len(latencies) * 0.95 + 0.999) - 1)], 3)
    metrics["latency_sample_count"] = len(latencies)
    metrics["citation_locator_valid_rate"] = round(
        sum(item.get("citation", {}).get("locator") == item.get("evidence_id") and item.get("citation", {}).get("page") is not None for item in evidence) / max(1, len(evidence)),
        4,
    )
    fallback = OptionRetrievalService(hybrid=SmokeHybrid(fail_vector=True), scope_guard=ScopeGuard(allow_unknown=True)).retrieve(
        fixture, fixture["options"], doc_ids=fixture["doc_ids"], scope_queries=scope_queries
    )
    metrics["vector_fallback_rate"] = 1.0 if any("vector_unavailable" in item for item in fallback.get("fallbacks", [])) else 0.0
    output = {
        "dataset_version": fixture.get("dataset_version"),
        "source": fixture.get("source"),
        "metrics": metrics,
        "option_keys": report.get("option_keys", []),
        "covered_options": report.get("covered_options", []),
        "missing_options": report.get("missing_options", []),
        "evidence_ids": [item.get("evidence_id") for item in evidence],
        "trace": report.get("trace", {}),
        "accuracy": None,
        "qps": None,
        "gpu_deployment": None,
        "notes": ["Synthetic option retrieval smoke only", "No answer accuracy, official score inference, QPS, or GPU deployment result is inferred"],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
