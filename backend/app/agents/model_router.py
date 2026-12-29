from __future__ import annotations

"""Role-aware model routing over one OpenAI-compatible local endpoint."""

from typing import Any

from backend.app.model_client import OpenAICompatibleClient


ROLE_PROMPTS = {
    "planner": "你是金融文档任务规划 Agent。只输出结构化任务计划，不直接回答问题。",
    "document_agent": "你是金融文档结构 Agent。识别章节、表格、单位和跨页关系。",
    "retrieval_agent": "你是证据检索 Agent。优先覆盖事实和文档，输出 evidence_id 和检索动作。",
    "table_analyst": "你是表格分析 Agent。只使用工具读取单元格和执行受限计算。",
    "verifier": "你是证据验证 Agent。检查断言是否被引用中的主体、时间、数值和条件支持。",
    "memory_agent": "你是记忆压缩 Agent。只保留导航信息和可回读 evidence_id。",
    "synthesizer": "你是答案整合 Agent。只能使用已通过验证的证据，并明确不确定性。",
}


class LogicalAgentRouter:
    """Route logical roles to a shared model process without copying weights."""

    def __init__(self, client: OpenAICompatibleClient):
        self.client = client

    def messages(self, role: str, task: str, context: str = "") -> list[dict[str, str]]:
        if role not in ROLE_PROMPTS:
            raise KeyError(f"unknown logical agent role: {role}")
        return [
            {"role": "system", "content": ROLE_PROMPTS[role]},
            {"role": "user", "content": f"任务：{task}\n\n受控上下文：\n{context}"},
        ]

    def invoke(
        self,
        role: str,
        task: str,
        context: str = "",
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        return self.client.chat(self.messages(role, task, context), tools=tools, max_tokens=max_tokens)
