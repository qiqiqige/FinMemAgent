from __future__ import annotations

import ast
import operator
from typing import Any

from backend.app.retrieval.service import RetrievalService
from backend.app.tools.registry import ToolRegistry, ToolSpec
from backend.app.tools.schemas import CalculateInput, ReadTableInput, SearchCorpusInput, VerifyCitationInput


_ALLOWED_OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg}


def _safe_calculate(node: ast.AST, variables: dict[str, float]) -> float:
    if isinstance(node, ast.Expression):
        return _safe_calculate(node.body, variables)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name) and node.id in variables:
        return float(variables[node.id])
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_OPERATORS:
        return _ALLOWED_OPERATORS[type(node.op)](_safe_calculate(node.operand, variables))
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_OPERATORS:
        left = _safe_calculate(node.left, variables)
        right = _safe_calculate(node.right, variables)
        if isinstance(node.op, ast.Div) and right == 0:
            raise ValueError("division by zero")
        return _ALLOWED_OPERATORS[type(node.op)](left, right)
    raise ValueError("expression contains a disallowed operation")


def calculate(payload: CalculateInput) -> dict[str, Any]:
    if len(payload.expression) > 300:
        raise ValueError("expression is too long")
    tree = ast.parse(payload.expression, mode="eval")
    value = _safe_calculate(tree, payload.variables)
    return {"value": value, "unit": payload.unit, "expression": payload.expression}


def build_default_registry(retrieval: RetrievalService | None = None) -> ToolRegistry:
    service = retrieval or RetrievalService()

    def search_corpus(payload: SearchCorpusInput) -> dict[str, Any]:
        items = service.search(
            payload.query,
            doc_ids=payload.doc_ids,
            top_k=payload.top_k,
            table_only=payload.mode == "table",
            include_parents=True,
        )
        return {"status": "ok", "query": payload.query, "items": items, "count": len(items), "mode": payload.mode}

    def read_table(payload: ReadTableInput) -> dict[str, Any]:
        matches = [
            chunk for chunk in service.index.all_chunks()
            if chunk.doc_id == payload.doc_id and chunk.table_id == payload.table_id
        ]
        if not matches:
            return {"status": "not_found", "doc_id": payload.doc_id, "table_id": payload.table_id, "rows": []}
        chunk = matches[0]
        rows = chunk.metadata.get("rows") or chunk.text.splitlines()
        if payload.rows is not None:
            rows = [rows[index] for index in payload.rows if 0 <= index < len(rows)]
        return {"status": "ok", "doc_id": payload.doc_id, "table_id": payload.table_id, "rows": rows, "unit": chunk.metadata.get("unit")}

    def verify_citation(payload: VerifyCitationInput) -> dict[str, Any]:
        claim = " ".join(payload.claim.split())
        quote = " ".join(payload.quote.split())
        supported = bool(quote) and quote.lower() in claim.lower()
        return {"supported": supported, "doc_id": payload.doc_id, "locator": payload.locator, "quote": payload.quote}

    registry = ToolRegistry()
    registry.register(ToolSpec("search_corpus", "BM25/FTS evidence retrieval with document filters", SearchCorpusInput, search_corpus))
    registry.register(ToolSpec("read_table", "read table cells with units and coordinates", ReadTableInput, read_table))
    registry.register(ToolSpec("calculate", "safe financial calculation in a restricted AST", CalculateInput, calculate))
    registry.register(ToolSpec("verify_citation", "check claim-to-source support", VerifyCitationInput, verify_citation))
    return registry
