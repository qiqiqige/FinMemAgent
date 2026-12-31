from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
FIXTURE = ROOT / "data" / "smoke_input.json"
RESULT = ROOT / "results" / "smoke-report.json"


def main() -> int:
    from backend.app.retrieval.entity_scope_contracts import ScopeQuery
    from backend.app.retrieval.scope_guard import ScopeGuard, scope_compatible

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    candidates = fixture["candidates"]
    query = ScopeQuery(raw_query="甲公司 2025 年报", required={"company_name": "甲公司", "fiscal_year": "2025"})
    guard = ScopeGuard(allow_unknown=False)
    result = guard.filter_with_trace(candidates, query)
    selected = result.candidates
    locator_valid = all(
        item.get("citation", {}).get("locator") == item.get("evidence_id")
        and item.get("citation", {}).get("page") is not None
        for item in selected
    )
    child = {"metadata": {"scope_key": "scope_a"}, "doc_id": "doc-a"}
    parent = {"metadata": {"scope_key": "scope_a"}, "doc_id": "doc-a"}
    other_parent = {"metadata": {"scope_key": "scope_b"}, "doc_id": "doc-a"}
    report = {
        "dataset_version": fixture.get("dataset_version"),
        "source": fixture.get("source"),
        "metrics": {
            "scope_match_rate": round(len(selected) / len(candidates), 4),
            "cross_scope_leak_rate": round(sum(item.get("metadata", {}).get("company_name") != "甲公司" for item in selected) / max(1, len(selected)), 4),
            "ambiguous_query_clarification_rate": 1.0 if result.clarification_required else 0.0,
            "version_isolation_rate": 1.0 if all(item.get("metadata", {}).get("fiscal_year") == "2025" for item in selected) else 0.0,
            "scope_metadata_completeness": round(sum(bool(item.get("metadata", {}).get("scope")) for item in selected) / max(1, len(selected)), 4),
            "citation_scope_valid_rate": 1.0 if locator_valid else 0.0,
            "parent_scope_compatible": 1.0 if scope_compatible(child, parent) else 0.0,
            "cross_scope_parent_blocked": 1.0 if not scope_compatible(child, other_parent) else 0.0,
        },
        "selected_evidence_ids": [item.get("evidence_id") for item in selected],
        "clarification_required": result.clarification_required,
        "trace": result.trace,
        "accuracy": None,
        "qps": None,
        "gpu_deployment": None,
        "notes": ["Synthetic scope smoke only", "No answer accuracy, QPS, or GPU deployment result is inferred"],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
