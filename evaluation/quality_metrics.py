from __future__ import annotations

"""Evidence-first quality metrics for evaluation records.

The functions in this module consume mappings or Pydantic-like objects. They
keep the metric layer independent from the dataset loader so a reviewed record
can be evaluated before or after it is materialized as an ``EvaluationRecord``.
"""

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any


def _as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "model_dump"):
        try:
            dumped = value.model_dump(mode="json")
        except TypeError:
            dumped = value.model_dump()
        if isinstance(dumped, Mapping):
            return dumped
    if hasattr(value, "__dict__"):
        return vars(value)
    return {}


def _value(record: Any, key: str, default: Any = None) -> Any:
    data = _as_mapping(record)
    return data.get(key, default)


def _records(records: Iterable[Any]) -> list[Mapping[str, Any]]:
    return [_as_mapping(record) for record in records]


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return float(value)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y", "pass", "passed", "supported", "success"}:
            return True
        if normalized in {"false", "0", "no", "n", "fail", "failed", "unsupported", "error"}:
            return False
    return None


def _mean(values: Sequence[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 6)


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 6)


def _metric_result(
    value: float | None,
    *,
    sample_count: int,
    eligible_count: int,
    excluded_count: int = 0,
    limitations: Sequence[str] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "value": value,
        "sample_count": sample_count,
        "eligible_count": eligible_count,
        "excluded_count": excluded_count,
    }
    if limitations:
        result["limitations"] = list(dict.fromkeys(limitations))
    else:
        result["limitations"] = []
    result.update(extra)
    return result


def _nested(record: Mapping[str, Any], section: str, key: str, default: Any = None) -> Any:
    section_value = record.get(section)
    if isinstance(section_value, Mapping):
        return section_value.get(key, default)
    return default


def _iter_items(record: Mapping[str, Any], *keys: str) -> list[Mapping[str, Any]]:
    for key in keys:
        value = record.get(key)
        if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            return [item for item in value if isinstance(item, Mapping)]
    return []


def _metric_flags(
    records: Sequence[Mapping[str, Any]],
    extractor: Any,
    *,
    metric_name: str,
) -> dict[str, Any]:
    values: list[float] = []
    excluded = 0
    for record in records:
        result = extractor(record)
        if result is None:
            excluded += 1
        else:
            values.append(float(result))
    limitations: list[str] = []
    if not values:
        limitations.append(f"no records contain {metric_name} inputs")
    return _metric_result(
        _mean(values),
        sample_count=len(records),
        eligible_count=len(values),
        excluded_count=excluded,
        limitations=limitations,
    )


def citation_locator_validity(records: Iterable[Any]) -> dict[str, Any]:
    """Measure citations with a document and usable page or locator."""

    rows = _records(records)
    total = valid = 0
    for record in rows:
        citations = _iter_items(record, "citations")
        for citation in citations:
            total += 1
            page = citation.get("page")
            locator = str(citation.get("locator") or citation.get("evidence_id") or "").strip()
            doc_id = str(citation.get("doc_id") or "").strip()
            page_number = _float(page)
            if doc_id and ((page_number is not None and page_number > 0) or locator):
                valid += 1
    limitations = [] if total else ["no citations were supplied"]
    return _metric_result(
        _ratio(valid, total),
        sample_count=len(rows),
        eligible_count=total,
        excluded_count=0,
        limitations=limitations,
        valid_citations=valid,
        total_citations=total,
    )


def citation_support_rate(records: Iterable[Any], threshold: float = 0.5) -> dict[str, Any]:
    """Measure citation support from booleans or support scores."""

    rows = _records(records)
    total = supported = 0
    for record in rows:
        citations = _iter_items(record, "citations")
        for citation in citations:
            support = _bool(citation.get("supported"))
            if support is None:
                score = _float(citation.get("support_score"))
                support = score >= threshold if score is not None else None
            if support is None:
                continue
            total += 1
            supported += int(support)
    limitations = [] if total else ["no citation support labels or scores were supplied"]
    return _metric_result(
        _ratio(supported, total),
        sample_count=len(rows),
        eligible_count=total,
        excluded_count=0,
        limitations=limitations,
        supported_citations=supported,
        total_citations=total,
        threshold=threshold,
    )


def cross_document_coverage(records: Iterable[Any]) -> dict[str, Any]:
    """Measure how many required documents are represented in evidence."""

    rows = _records(records)
    values: list[float] = []
    for record in rows:
        direct = _bool(record.get("cross_document_covered"))
        if direct is not None:
            values.append(float(direct))
            continue
        required = record.get("required_doc_ids") or record.get("expected_doc_ids") or []
        if not required:
            required = record.get("doc_ids") or []
        if isinstance(required, str):
            required = [required]
        required_set = {str(item) for item in required if str(item).strip()}
        if not required_set:
            continue
        used: set[str] = set()
        for item in _iter_items(record, "citations", "evidence"):
            doc_id = item.get("doc_id")
            if doc_id:
                used.add(str(doc_id))
        values.append(len(required_set & used) / len(required_set))
    limitations = [] if values else ["no records declared required document ids"]
    return _metric_result(
        _mean(values),
        sample_count=len(rows),
        eligible_count=len(values),
        excluded_count=len(rows) - len(values),
        limitations=limitations,
    )


def fact_coverage(records: Iterable[Any]) -> dict[str, Any]:
    """Measure covered required facts from explicit fact ids or fact labels."""

    rows = _records(records)
    values: list[float] = []
    for record in rows:
        direct = _float(record.get("fact_coverage"))
        if direct is not None:
            values.append(max(0.0, min(1.0, direct)))
            continue
        required = record.get("required_fact_ids") or []
        covered = set(record.get("covered_fact_ids") or [])
        if required:
            required_set = {str(item) for item in required}
            values.append(len(required_set & {str(item) for item in covered}) / len(required_set))
            continue
        facts = _iter_items(record, "facts", "fact_labels")
        if facts:
            known = [_bool(item.get("covered", item.get("supported"))) for item in facts]
            known = [item for item in known if item is not None]
            if known:
                values.append(sum(known) / len(known))
    limitations = [] if values else ["no required or covered fact labels were supplied"]
    return _metric_result(
        _mean(values),
        sample_count=len(rows),
        eligible_count=len(values),
        excluded_count=len(rows) - len(values),
        limitations=limitations,
    )


def unsupported_claim_rate(records: Iterable[Any]) -> dict[str, Any]:
    """Measure claims that lack supporting evidence."""

    rows = _records(records)
    total = unsupported = 0
    for record in rows:
        claims = _iter_items(record, "claims", "claim_labels")
        if claims:
            for claim in claims:
                supported = _bool(claim.get("supported"))
                if supported is None:
                    supported = _bool(claim.get("is_supported"))
                if supported is None:
                    continue
                total += 1
                unsupported += int(not supported)
            continue
        value = _float(record.get("unsupported_claim_rate"))
        if value is None:
            direct_unsupported = _float(record.get("unsupported_claims"))
            direct_total = _float(record.get("total_claims"))
            if direct_unsupported is not None and direct_total and direct_total > 0:
                value = direct_unsupported / direct_total
            elif direct_unsupported is not None:
                value = direct_unsupported
        if value is None:
            value = _float(_nested(record, "quality", "unsupported_claim_rate"))
        if value is not None:
            total += 1
            unsupported += value
    limitations = [] if total else ["no claim support labels were supplied"]
    return _metric_result(
        round(unsupported / total, 6) if total else None,
        sample_count=len(rows),
        eligible_count=total,
        excluded_count=0,
        limitations=limitations,
        unsupported_claims=unsupported,
        total_claims=total,
    )


def unit_consistency_rate(records: Iterable[Any]) -> dict[str, Any]:
    rows = _records(records)

    def extract(record: Mapping[str, Any]) -> float | None:
        direct = _bool(record.get("unit_consistent"))
        if direct is not None:
            return float(direct)
        direct = _bool(_nested(record, "quality", "unit_consistent"))
        if direct is not None:
            return float(direct)
        checks = _iter_items(record, "unit_checks")
        if checks:
            values = [_bool(item.get("consistent", item.get("passed"))) for item in checks]
            values = [item for item in values if item is not None]
            return sum(values) / len(values) if values else None
        return None

    return _metric_flags(rows, extract, metric_name="unit consistency")


def table_structure_completeness(records: Iterable[Any]) -> dict[str, Any]:
    rows = _records(records)

    def extract(record: Mapping[str, Any]) -> float | None:
        direct = _float(record.get("table_structure_completeness"))
        if direct is not None:
            return max(0.0, min(1.0, direct))
        direct = _bool(record.get("table_structure_complete"))
        if direct is not None:
            return float(direct)
        direct = _float(_nested(record, "quality", "table_structure_completeness"))
        if direct is not None:
            return max(0.0, min(1.0, direct))
        tables = _iter_items(record, "tables", "table_checks")
        if tables:
            values = []
            for table in tables:
                complete = _bool(table.get("complete", table.get("valid")))
                if complete is not None:
                    values.append(float(complete))
            return sum(values) / len(values) if values else None
        return None

    return _metric_flags(rows, extract, metric_name="table structure")


def tool_success_rate(records: Iterable[Any]) -> dict[str, Any]:
    rows = _records(records)
    total = success = 0
    for record in rows:
        calls = _iter_items(record, "tool_calls", "tools")
        if not calls:
            trace = _iter_items(record, "trace")
            calls = [item for item in trace if item.get("tool") or item.get("tool_name")]
        if not calls:
            trace = _iter_items(record, "trace")
            calls = [item for item in trace if _bool(item.get("success")) is not None]
        for call in calls:
            result = _bool(call.get("success", call.get("ok")))
            if result is None:
                status = str(call.get("status") or "").lower()
                if status in {"success", "succeeded", "ok", "completed"}:
                    result = True
                elif status in {"error", "failed", "failure"}:
                    result = False
            if result is not None:
                total += 1
                success += int(result)
    limitations = [] if total else ["no tool call outcomes were supplied"]
    return _metric_result(
        _ratio(success, total),
        sample_count=len(rows),
        eligible_count=total,
        excluded_count=0,
        limitations=limitations,
        successful_calls=success,
        total_calls=total,
    )


def tokens_per_query(records: Iterable[Any]) -> dict[str, Any]:
    rows = _records(records)
    values: list[float] = []
    for record in rows:
        token_value = record.get("token_used")
        if token_value is None:
            usage = record.get("token_usage")
            if isinstance(usage, Mapping):
                token_value = usage.get("total", usage.get("total_tokens"))
        number = _float(token_value)
        if number is not None and number >= 0:
            values.append(number)
    limitations = [] if values else ["no token usage values were supplied"]
    return _metric_result(
        _mean(values),
        sample_count=len(rows),
        eligible_count=len(values),
        excluded_count=len(rows) - len(values),
        limitations=limitations,
        total_tokens=round(sum(values), 6) if values else 0,
    )


def p95_latency_ms(records: Iterable[Any]) -> dict[str, Any]:
    rows = _records(records)
    values: list[float] = []
    for record in rows:
        value = record.get("latency_ms")
        if value is None:
            value = record.get("latency")
        number = _float(value)
        if number is not None and number >= 0:
            values.append(number)
    values.sort()
    limitations: list[str] = []
    if not values:
        limitations.append("no latency values were supplied")
        percentile = None
    else:
        position = 0.95 * (len(values) - 1)
        lower = int(position)
        upper = min(lower + 1, len(values) - 1)
        fraction = position - lower
        percentile = round(values[lower] + (values[upper] - values[lower]) * fraction, 6)
        if len(values) < 20:
            limitations.append("p95 uses linear interpolation over fewer than 20 observations")
    return _metric_result(
        percentile,
        sample_count=len(rows),
        eligible_count=len(values),
        excluded_count=len(rows) - len(values),
        limitations=limitations,
        observations=sorted(values),
        small_sample=len(values) < 20,
    )


def clarification_correctness(records: Iterable[Any]) -> dict[str, Any]:
    rows = _records(records)
    values: list[float] = []
    for record in rows:
        value = _bool(record.get("clarification_correct"))
        if value is None:
            value = _bool(_nested(record, "quality", "clarification_correct"))
        if value is not None:
            values.append(float(value))
    limitations = [] if values else ["no clarification correctness labels were supplied"]
    return _metric_result(
        _mean(values),
        sample_count=len(rows),
        eligible_count=len(values),
        excluded_count=len(rows) - len(values),
        limitations=limitations,
    )


def eligible_accuracy(records: Iterable[Any]) -> dict[str, Any]:
    """Compute accuracy only for reviewed records explicitly marked as gold."""

    rows = _records(records)
    eligible: list[Mapping[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for record in rows:
        kind = str(record.get("record_kind") or record.get("kind") or "").lower()
        is_gold = bool(record.get("is_training_gold", False))
        gold = record.get("gold_answer")
        if kind == "human_review" and is_gold and str(gold or "").strip():
            eligible.append(record)
        else:
            excluded.append(
                {
                    "qid": record.get("qid"),
                    "record_kind": kind or None,
                    "reason": "requires human_review and is_training_gold with gold_answer",
                }
            )
    if not eligible:
        return {
            "accuracy": None,
            "correct": 0,
            "total": 0,
            "accuracy_eligible_count": 0,
            "excluded_count": len(excluded),
            "excluded_records": excluded,
            "limitations": ["no human-reviewed training-gold records were supplied"],
        }
    correct = 0
    errors: list[dict[str, Any]] = []
    for record in eligible:
        prediction = str(record.get("answer") or record.get("prediction") or "").strip().upper()
        gold = str(record.get("gold_answer") or "").strip().upper()
        if prediction == gold:
            correct += 1
        else:
            errors.append({"qid": record.get("qid"), "gold": gold, "prediction": prediction})
    return {
        "accuracy": round(correct / len(eligible), 6),
        "correct": correct,
        "total": len(eligible),
        "accuracy_eligible_count": len(eligible),
        "excluded_count": len(excluded),
        "excluded_records": excluded,
        "errors": errors,
        "limitations": [],
    }


def aggregate_quality_report(
    records: Iterable[Any],
    *,
    dataset_version: str = "unknown",
    input_hash: str | None = None,
    config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a reproducible report for weak-label and reviewed records."""

    rows = _records(records)
    source_breakdown = Counter(str(row.get("source") or "unknown") for row in rows)
    kind_breakdown = Counter(str(row.get("record_kind") or row.get("kind") or "unknown") for row in rows)
    eligibility_breakdown = Counter(str(row.get("eligibility") or "unknown") for row in rows)
    metric_functions = {
        "table_structure_completeness": table_structure_completeness,
        "citation_locator_validity": citation_locator_validity,
        "citation_support_rate": citation_support_rate,
        "cross_document_coverage": cross_document_coverage,
        "fact_coverage": fact_coverage,
        "unsupported_claim_rate": unsupported_claim_rate,
        "unit_consistency_rate": unit_consistency_rate,
        "tool_success_rate": tool_success_rate,
        "tokens_per_query": tokens_per_query,
        "p95_latency_ms": p95_latency_ms,
        "clarification_correctness": clarification_correctness,
    }
    metrics = {name: function(rows) for name, function in metric_functions.items()}
    accuracy = eligible_accuracy(rows)
    limitations: list[str] = []
    if not rows:
        limitations.append("input dataset is empty")
    if accuracy["accuracy"] is None:
        limitations.append("accuracy is unavailable without human-reviewed training-gold records")
    for name, metric in metrics.items():
        limitations.extend(f"{name}: {item}" for item in metric.get("limitations", []))
    return {
        "dataset_version": dataset_version,
        "input_hash": input_hash,
        "config": dict(config or {}),
        "record_count": len(rows),
        "source_breakdown": dict(source_breakdown),
        "record_kind_breakdown": dict(kind_breakdown),
        "training_eligibility": dict(eligibility_breakdown),
        "metrics": metrics,
        "accuracy": accuracy,
        "accuracy_eligible_count": accuracy.get("accuracy_eligible_count", 0),
        "excluded_records": accuracy.get("excluded_records", []),
        "limitations": list(dict.fromkeys(limitations)),
    }


# Names used by callers that prefer a runner-style API.
run_quality_evaluation = aggregate_quality_report
compute_quality_report = aggregate_quality_report


__all__ = [
    "aggregate_quality_report",
    "citation_locator_validity",
    "citation_support_rate",
    "clarification_correctness",
    "compute_quality_report",
    "cross_document_coverage",
    "eligible_accuracy",
    "fact_coverage",
    "p95_latency_ms",
    "run_quality_evaluation",
    "table_structure_completeness",
    "tokens_per_query",
    "tool_success_rate",
    "unit_consistency_rate",
    "unsupported_claim_rate",
]
