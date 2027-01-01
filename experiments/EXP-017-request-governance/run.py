from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

FIXTURE = ROOT / "data" / "cases.json"
RESULT = ROOT / "results" / "smoke-report.json"


def main() -> int:
    from backend.app.governance.rate_limit import RateLimitKey, TokenBucketLimiter
    from backend.app.governance.request_context import GovernanceError, RequestContext
    from backend.app.governance.secrets import EnvironmentSecretProvider, SecretRef, SecretResolutionError, redact_secrets
    from backend.app.governance.timeout_policy import TimeoutPolicy

    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
    provider = EnvironmentSecretProvider({"OPENAI_API_KEY": "sk-test-redacted"}, mode="dev")
    secret_success = False
    redaction_pass = False
    try:
        resolved = provider.resolve(SecretRef("OPENAI_API_KEY"))
        secret_success = bool(resolved and resolved.value == "sk-test-redacted")
        redaction_pass = "sk-test-redacted" not in json.dumps(redact_secrets({"value": resolved.value}, [resolved.value]))
    except SecretResolutionError:
        resolved = None
    missing_rejected = False
    try:
        provider.resolve(SecretRef("MISSING_SECRET"))
    except SecretResolutionError as exc:
        missing_rejected = exc.code == "secret_missing"

    limiter = TokenBucketLimiter(capacity=2, refill_rate_per_second=1, clock=lambda: 0.0)
    key_a = RateLimitKey("ws-a", "alice", "/v1/chat")
    key_b = RateLimitKey("ws-b", "alice", "/v1/chat")
    decisions_a = [limiter.check(key_a, now=0.0) for _ in range(3)]
    decision_b = limiter.check(key_b, now=0.0)
    rate_limit_denied = sum(not item.allowed for item in decisions_a) == 1
    workspace_isolation = decision_b.allowed and decision_b.key != decisions_a[0].key

    cancel_context = RequestContext(request_id="req-cancel", workspace_id="ws-a")
    cancel_context.cancel("client_disconnect")
    cancel_propagated = False
    try:
        cancel_context.check()
    except GovernanceError as exc:
        cancel_propagated = exc.code == "client_disconnect"
    deadline_context = RequestContext.from_timeout(0, request_id="req-deadline")
    deadline_enforced = False
    try:
        deadline_context.check()
    except GovernanceError as exc:
        deadline_enforced = exc.code == "deadline_exceeded"

    policy = TimeoutPolicy(max_retries=2)
    retryable = policy.can_retry(GovernanceError("upstream_timeout", retryable=True), 0)
    non_retryable = not policy.can_retry(GovernanceError("auth_denied", retryable=True), 0)
    report = {
        "case_count": len(cases),
        "secret_resolution_success_rate": 1.0 if secret_success else 0.0,
        "secret_missing_rejected": missing_rejected,
        "secret_redaction_pass_rate": 1.0 if redaction_pass else 0.0,
        "rate_limit_deny_rate": sum(not item.allowed for item in decisions_a) / len(decisions_a),
        "workspace_key_isolation_rate": 1.0 if workspace_isolation else 0.0,
        "cancel_propagation_rate": 1.0 if cancel_propagated else 0.0,
        "deadline_enforcement_rate": 1.0 if deadline_enforced else 0.0,
        "retry_policy_correctness": 1.0 if retryable and non_retryable else 0.0,
        "real_model_call": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Synthetic request governance smoke only",
            "Secret values are omitted from report and redacted before serialization",
            "No production secret manager or distributed Redis limiter was contacted",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
