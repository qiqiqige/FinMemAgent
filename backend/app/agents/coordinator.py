from __future__ import annotations

from typing import Any

from backend.app.agents.contracts import AGENT_ROLES, AgentMessage, ROLE_CONTRACTS


class MultiAgentCoordinator:
    """Typed message bus for logical Agents sharing one model endpoint."""

    _chain = (
        ("planner", "document_agent"),
        ("document_agent", "retrieval_agent"),
        ("retrieval_agent", "table_analyst"),
        ("table_analyst", "verifier"),
        ("verifier", "memory_agent"),
        ("memory_agent", "synthesizer"),
    )

    def manifest(self) -> list[dict[str, Any]]:
        return [
            {
                "role": role,
                "contract": ROLE_CONTRACTS[role],
                "model_route": "shared-qwen-local",
                "endpoint_env": "MODEL_BASE_URL",
                "trace_required": True,
            }
            for role in AGENT_ROLES
        ]

    def handoff_plan(self, thread_id: str, task_type: str, token_budget: int = 0) -> list[dict[str, Any]]:
        per_agent = max(0, int(token_budget) // max(1, len(AGENT_ROLES))) if token_budget else 0
        return [
            AgentMessage(
                thread_id=thread_id,
                sender=sender,
                recipient=recipient,
                payload={"task_type": task_type, "input_contract": ROLE_CONTRACTS[recipient]["accepts"]},
                token_budget=per_agent or int(ROLE_CONTRACTS[sender]["token_budget"]),
                requires_ack=True,
            ).as_dict()
            for sender, recipient in self._chain
        ]

    def make_result(
        self,
        *,
        source: dict[str, Any],
        payload: dict[str, Any],
        kind: str = "result",
    ) -> dict[str, Any]:
        message = AgentMessage(
            thread_id=str(source.get("thread_id", "")),
            trace_id=str(source.get("trace_id", "")),
            sender=str(source.get("recipient", "")),
            recipient=str(source.get("sender", "")),
            kind=kind,
            payload=payload,
            token_budget=int(source.get("token_budget", 0)),
            requires_ack=False,
        )
        return message.as_dict()

    def validate_handoff(self, message: dict[str, Any]) -> tuple[bool, str]:
        try:
            parsed = AgentMessage.model_validate(message)
        except Exception as exc:
            return False, f"invalid_schema:{type(exc).__name__}"
        if parsed.sender not in AGENT_ROLES or parsed.recipient not in AGENT_ROLES:
            return False, "unknown_agent_role"
        if parsed.sender == parsed.recipient:
            return False, "self_handoff_not_allowed"
        if parsed.kind == "handoff" and (parsed.sender, parsed.recipient) not in self._chain:
            return False, "handoff_edge_not_allowed"
        return True, "ok"

    def validate_plan(self, messages: list[dict[str, Any]]) -> list[str]:
        errors: list[str] = []
        for index, message in enumerate(messages):
            valid, reason = self.validate_handoff(message)
            if not valid:
                errors.append(f"{index}:{reason}")
        return errors
