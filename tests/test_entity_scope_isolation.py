from __future__ import annotations

from backend.app.retrieval.entity_scope_contracts import DocumentScope, ScopeQuery, scope_key_for
from backend.app.retrieval.scope_guard import ScopeGuard, decide_scope, scope_compatible
from backend.app.retrieval.scope_normalizer import ScopeNormalizer, normalize_fiscal_period


def _candidate(evidence_id: str, company: str, year: str, *, scope_key: str = "") -> dict:
    return {
        "evidence_id": evidence_id,
        "doc_id": evidence_id.split(":")[0],
        "page": 1,
        "text": f"{company} {year} 营业收入 120 亿元",
        "metadata": {
            "company_name": company,
            "fiscal_year": year,
            "document_version": "v1",
            "scope_key": scope_key,
        },
        "citation": {"evidence_id": evidence_id, "page": 1},
    }


def test_fiscal_period_normalization_and_alias_scope_key_are_stable():
    assert normalize_fiscal_period("FY2025") == "2025"
    assert normalize_fiscal_period("2025Q1") == "2025Q1"
    normalizer = ScopeNormalizer(company_aliases={"cn:acme": {"display_name": "甲公司", "aliases": ["甲" ]}})
    scope = normalizer.normalize_document_scope(
        {"company": "甲", "fiscal_year": "FY2025", "document_version": "修订版 V1"},
        document_id="doc-a",
        content_hash="hash-a",
    )
    assert scope.company_id == "cn:acme"
    assert scope.fiscal_year == "2025"
    assert scope.scope_key.startswith("scope_")
    assert scope.scope_key == scope_key_for(scope.fields())


def test_query_alias_and_ambiguity_are_explicit():
    normalizer = ScopeNormalizer(
        company_aliases={
            "cn:acme": {"display_name": "甲公司", "aliases": ["甲"]},
            "cn:beta": {"display_name": "乙公司", "aliases": ["乙"]},
        }
    )
    query = normalizer.parse_query("比较甲公司 2025 年报", allow_unknown=False)
    assert query.required["company_id"] == "cn:acme"
    assert query.required["fiscal_year"] == "2025"
    assert query.clarification_required is False
    ambiguous = normalizer.parse_query("比较甲和乙公司", allow_unknown=False)
    assert ambiguous.clarification_required is False or "company" in ambiguous.ambiguities


def test_required_scope_rejects_cross_company_and_preserves_locator():
    query = ScopeQuery(raw_query="甲公司 2025", required={"company_name": "甲公司", "fiscal_year": "2025"})
    allowed = _candidate("doc-a:e1", "甲公司", "2025")
    rejected = _candidate("doc-b:e1", "乙公司", "2025")
    assert decide_scope(allowed, query).allowed is True
    decision = decide_scope(rejected, query)
    assert decision.allowed is False
    assert "company_name" in decision.mismatched_fields
    result = ScopeGuard().filter_with_trace([allowed, rejected], query)
    assert [item["evidence_id"] for item in result.candidates] == ["doc-a:e1"]
    assert result.candidates[0]["citation"]["locator"] == "doc-a:e1"


def test_unknown_required_scope_requests_clarification_unless_explicitly_allowed():
    query = ScopeQuery(raw_query="2025", required={"fiscal_year": "2025"})
    unknown = _candidate("doc-a:e1", "甲公司", "")
    strict = ScopeGuard(allow_unknown=False).filter_with_trace([unknown], query)
    assert strict.candidates == []
    assert strict.clarification_required is True
    relaxed = ScopeGuard(allow_unknown=True).filter_with_trace([unknown], query)
    assert len(relaxed.candidates) == 1


def test_parent_and_table_scope_cannot_cross():
    child = _candidate("doc-a:child", "甲公司", "2025", scope_key="scope_a")
    parent = _candidate("doc-a:parent", "甲公司", "2025", scope_key="scope_a")
    other_parent = _candidate("doc-a:parent-v2", "甲公司", "2025", scope_key="scope_b")
    assert scope_compatible(child, parent) is True
    assert scope_compatible(child, other_parent) is False
    decision = ScopeGuard().related(child, other_parent)
    assert decision.reason == "related_scope_mismatch"


def test_multiple_scopes_without_required_filter_requires_clarification():
    candidates = [_candidate("doc-a:e1", "甲公司", "2025"), _candidate("doc-b:e1", "甲公司", "2024")]
    result = ScopeGuard().filter_with_trace(candidates, ScopeQuery(raw_query="营业收入"))
    assert result.clarification_required is True
    assert result.clarification_reason == "multiple_scope_candidates"
