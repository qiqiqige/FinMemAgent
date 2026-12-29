from __future__ import annotations

from typing import Any

from backend.app.agents.coordinator import MultiAgentCoordinator
from backend.app.compression.context_policy import ContextCompressor


_coordinator = MultiAgentCoordinator()
_compressor = ContextCompressor()


def _trace(state: dict[str, Any], stage: str, detail: str, **extra: Any) -> list[dict[str, Any]]:
    trace = list(state.get("tool_trace", []))
    trace.append({"stage": stage, "detail": detail, **extra})
    return trace


def plan_task(state: dict[str, Any]) -> dict[str, Any]:
    query = state.get("query", "")
    lowered = query.lower()
    if any(word in query for word in ("表", "数值", "同比", "增长", "现金流", "研发投入")):
        task_type = "table_or_calculation"
    elif any(word in query for word in ("比较", "对比", "分别", "跨文档")):
        task_type = "cross_document_comparison"
    else:
        task_type = "evidence_qa"
    required = ["claim_support"]
    if task_type == "cross_document_comparison":
        required += ["document_a", "document_b"]
    if task_type == "table_or_calculation":
        required += ["value", "unit_or_period"]
    plan = [
        {"step": 1, "agent": "retrieval", "goal": "decompose query and retrieve balanced evidence"},
        {"step": 2, "agent": "table_analyst", "goal": "read structured tables and calculate when needed"},
        {"step": 3, "agent": "verifier", "goal": "check claim-to-citation support and contradictions"},
        {"step": 4, "agent": "synthesizer", "goal": "answer with citations and uncertainty"},
    ]
    return {
        "task_type": task_type,
        "required_facts": required,
        "plan": plan,
        "route_action": task_type,
        "agent_messages": _coordinator.handoff_plan(state.get("thread_id", ""), task_type),
        "tool_trace": _trace(state, "planner", f"classified as {task_type}", plan_steps=len(plan)),
    }


def retrieve_evidence(state: dict[str, Any]) -> dict[str, Any]:
    budget = max(256, int(state.get("token_budget", 4000)) // 2)
    packed = _compressor.pack(
        state.get("candidate_evidence", []),
        set(state.get("required_facts", [])),
        token_budget=budget,
        max_items=10,
    )
    return {
        "selected_evidence": packed.selected,
        "compressed_context": packed.context,
        "compression_stats": packed.stats,
        "token_used": packed.token_used,
        "tool_trace": _trace(
            state,
            "retrieval",
            "compressed evidence under budget",
            candidate_count=len(state.get("candidate_evidence", [])),
            selected_count=len(packed.selected),
            compression_ratio=packed.stats.get("compression_ratio", 1.0),
        ),
    }


def analyze_tables(state: dict[str, Any]) -> dict[str, Any]:
    table_items = [item for item in state.get("selected_evidence", []) if item.get("kind") == "table"]
    return {
        "table_facts": [
            {"evidence_id": item.get("evidence_id"), "doc_id": item.get("doc_id"), "status": "needs_calculator"}
            for item in table_items
        ],
        "tool_trace": _trace(state, "table_analyst", "prepared table facts for typed calculator"),
    }


def verify_evidence(state: dict[str, Any]) -> dict[str, Any]:
    selected = state.get("selected_evidence", [])
    citations = [item.get("citation") for item in selected if item.get("citation")]
    has_low_support = any(float(item.get("support_score", 0.0)) < 0.45 for item in selected)
    insufficient = len(selected) == 0 or len(citations) == 0 or has_low_support
    quality = {
        "citation_coverage": 0.0 if not selected else len(citations) / len(selected),
        "mean_support": 0.0 if not selected else sum(float(x.get("support_score", 0.0)) for x in selected) / len(selected),
    }
    return {
        "citations": citations,
        "quality": quality,
        "needs_clarification": insufficient,
        "tool_trace": _trace(
            state,
            "verifier",
            "evidence support checked",
            citations=len(citations),
            needs_clarification=insufficient,
        ),
    }


def clarify_request(state: dict[str, Any]) -> dict[str, Any]:
    missing = state.get("required_facts", [])
    answer = (
        "当前证据不足以支持可审计结论。请补充或确认以下信息后重试："
        + "、".join(missing)
        + "。"
    )
    return {
        "answer": answer,
        "status": "needs_clarification",
        "tool_trace": _trace(state, "clarifier", "requested missing scope or evidence", missing=missing),
    }


def synthesize_answer(state: dict[str, Any]) -> dict[str, Any]:
    if state.get("needs_clarification"):
        answer = "当前证据不足以支持可审计结论。请限定公司、年度或文档范围后再检索。"
        status = "needs_clarification"
    else:
        citations = state.get("citations", [])
        evidence = state.get("selected_evidence", [])
        lines = ["基于已通过验证和预算筛选的原文证据："]
        for item in evidence[:5]:
            page = item.get("page") or (item.get("citation") or {}).get("page") or "?"
            lines.append(f"- [{item.get('doc_id', '')} p.{page}] {str(item.get('text', '')).strip()}")
        if not evidence:
            lines.append("没有可发布的证据片段。")
        answer = "\n".join(lines)
        if citations:
            answer += f"\n\n共保留 {len(citations)} 条可追溯引用。"
        status = "completed"
    return {
        "answer": answer,
        "status": status,
        "tool_trace": _trace(state, "synthesizer", "answer assembled with citation policy"),
    }
