"""User-safe explanations for model service health responses."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit


def _safe_endpoint(value: Any) -> str:
    try:
        parsed = urlsplit(str(value or ""))
        if not parsed.scheme or not parsed.netloc:
            return ""
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", ""))
    except Exception:
        return ""


def explain_model_health(raw: dict[str, Any]) -> dict[str, Any]:
    enabled = bool(raw.get("enabled"))
    ok = bool(raw.get("ok"))
    status = str(raw.get("status", "unknown"))
    if not enabled or status == "disabled":
        state, reason, message, action, retryable = "disabled", "model_calls_disabled", "真实模型调用默认关闭，系统仍可用确定性证据链回答。", "如需调用模型，请设置 ENABLE_MODEL_CALLS=1 并启动兼容接口。", False
    elif ok:
        state, reason, message, action, retryable = "ready", "model_endpoint_ready", "模型服务在线。", "可以继续提问。", True
    elif status == "unavailable":
        state, reason, message, action, retryable = "offline", "model_endpoint_unavailable", "模型服务暂时不可用，当前回答会保留证据门结果。", "检查模型服务地址、网络和服务日志后重试。", True
    else:
        state, reason, message, action, retryable = "degraded", "model_health_unknown", "模型服务状态需要检查。", "稍后刷新状态或继续使用证据链回答。", True
    return {
        "state": state,
        "available": ok,
        "model": str(raw.get("model", "")),
        "endpoint": _safe_endpoint(raw.get("base_url", raw.get("endpoint", ""))),
        "reason_code": reason,
        "user_message": message,
        "next_action": action,
        "retryable": retryable,
        "raw_status": status,
    }


__all__ = ["explain_model_health"]
