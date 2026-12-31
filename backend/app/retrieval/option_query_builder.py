"""Independent option query construction with no cross-option text leakage."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .option_contracts import OptionQuery


def _get(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _question_parts(question: Any, options: Optional[Mapping[str, str]]) -> Tuple[str, str, Dict[str, str], List[str]]:
    question_id = str(_get(question, "qid", _get(question, "question_id", "")) or "")
    question_text = _clean(_get(question, "question", _get(question, "raw_query", question if isinstance(question, str) else "")))
    source_options = options if options is not None else _get(question, "options", {})
    option_map = {str(key): _clean(value) for key, value in dict(source_options or {}).items() if _clean(value)}
    doc_ids = [str(item) for item in (_get(question, "doc_ids", []) or []) if str(item)]
    return question_id, question_text, option_map, doc_ids


def build_option_query(
    question: Any,
    option_key: str,
    option_text: Optional[str] = None,
    *,
    options: Optional[Mapping[str, str]] = None,
    doc_ids: Optional[Sequence[str]] = None,
    scope_query: Any = None,
    top_k: int = 8,
    request_id: str = "",
) -> OptionQuery:
    question_id, question_text, option_map, question_doc_ids = _question_parts(question, options)
    key = str(option_key)
    text = _clean(option_text if option_text is not None else option_map.get(key, ""))
    variants: List[str] = []
    if question_text:
        variants.append(question_text)
    if question_text and text:
        variants.append(f"{question_text} {text}")
    if text:
        variants.append(text)
    variants = list(dict.fromkeys(variants))
    return OptionQuery(
        question_id=question_id,
        option_key=key,
        option_text=text,
        query_variants=variants,
        doc_ids=[str(item) for item in (doc_ids if doc_ids is not None else question_doc_ids)],
        scope_query=scope_query,
        top_k=top_k,
        request_id=request_id,
        trace=[{"option_key": key, "variant_count": len(variants), "source": "independent_option_builder"}],
    )


def build_option_queries(
    question: Any,
    options: Optional[Mapping[str, str]] = None,
    *,
    doc_ids: Optional[Sequence[str]] = None,
    scope_query: Any = None,
    top_k: int = 8,
    request_id: str = "",
) -> Dict[str, OptionQuery]:
    question_id, question_text, option_map, question_doc_ids = _question_parts(question, options)
    del question_id, question_text
    resolved_doc_ids = list(doc_ids if doc_ids is not None else question_doc_ids)
    return {
        key: build_option_query(
            question,
            key,
            text,
            options=option_map,
            doc_ids=resolved_doc_ids,
            scope_query=scope_query,
            top_k=top_k,
            request_id=request_id,
        )
        for key, text in sorted(option_map.items())
    }


def build_option_query_variants(question: Any, options: Optional[Mapping[str, str]] = None, **kwargs: Any) -> Dict[str, List[str]]:
    return {key: query.query_variants for key, query in build_option_queries(question, options, **kwargs).items()}


def option_queries_from_question(question: Any, **kwargs: Any) -> Dict[str, OptionQuery]:
    return build_option_queries(question, **kwargs)


__all__ = ["build_option_query", "build_option_queries", "build_option_query_variants", "option_queries_from_question"]
