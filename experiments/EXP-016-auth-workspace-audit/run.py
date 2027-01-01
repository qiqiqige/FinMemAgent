from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

FIXTURE = ROOT / "data" / "cases.json"
RESULT = ROOT / "results" / "smoke-report.json"
AUDIT_PATH = ROOT / "results" / "audit.jsonl"


def main() -> int:
    from backend.app.security.auth_contracts import AuthConfig, DocumentPermission, Principal, WorkspaceMember, parse_bearer_token
    from backend.app.security.workspace_acl import WorkspaceACL
    from backend.app.security.audit_log import AuditEvent, AuditLog

    cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
    if AUDIT_PATH.parent.exists():
        shutil.rmtree(AUDIT_PATH.parent)
    acl = WorkspaceACL(
        members=[
            WorkspaceMember("ws-a", "alice", "admin"),
            WorkspaceMember("ws-a", "bob", "member"),
            WorkspaceMember("ws-a", "carol", "member", "inactive"),
            WorkspaceMember("ws-b", "dave", "member"),
        ],
        permissions=[
            DocumentPermission("doc-a-1", "ws-a", ("read",), subject="alice"),
            DocumentPermission("doc-a-1", "ws-a", ("read",), subject="bob"),
        ],
    )
    audit = AuditLog(AUDIT_PATH)
    rows = []
    for case in cases:
        config = AuthConfig(mode=case["auth_mode"], allow_dev_tokens=case["auth_mode"] == "dev")
        auth = parse_bearer_token(f"Bearer {case['token']}" if case["token"] else None, config=config)
        principal = auth.principal
        if principal is not None:
            member = acl.member(case["workspace_id"], principal.subject)
            effective_auth = bool(auth.allowed and member is not None and member.status == "active")
        else:
            effective_auth = False
        access = acl.authorize_document(principal if effective_auth else None, case["doc_id"], case["workspace_id"], case["action"])
        allowed = bool(effective_auth and access.allowed)
        reason = access.reason if not allowed else "allowed"
        event = audit.append(
            AuditEvent.create(
                subject=principal.subject if principal else "anonymous",
                workspace_id=case["workspace_id"],
                action=case["action"],
                resource_type="document",
                resource_id=case["doc_id"],
                decision="allow" if allowed else "deny",
                reason=reason or auth.reason,
                request_id=case["case_id"],
            )
        )
        rows.append({
            "case_id": case["case_id"],
            "auth_allowed": effective_auth,
            "access_allowed": allowed,
            "expected_auth": case["expected_auth"],
            "expected_access": case["expected_access"],
            "auth_reason": auth.reason,
            "access_reason": reason,
            "audit_event_id": event.event_id,
        })

    auth_matches = sum(row["auth_allowed"] == row["expected_auth"] for row in rows)
    access_matches = sum(row["access_allowed"] == row["expected_access"] for row in rows)
    cross_cases = [row for row, case in zip(rows, cases) if case["case_id"] == "cross-workspace-document-deny"]
    prod_cases = [row for row, case in zip(rows, cases) if case["auth_mode"] == "prod"]
    report = {
        "case_count": len(cases),
        "auth_allow_rate": sum(row["auth_allowed"] for row in rows) / len(rows) if rows else 0.0,
        "auth_expectation_match_rate": auth_matches / len(rows) if rows else 0.0,
        "workspace_isolation_rate": sum(not row["access_allowed"] for row in cross_cases) / len(cross_cases) if cross_cases else 0.0,
        "access_expectation_match_rate": access_matches / len(rows) if rows else 0.0,
        "acl_deny_rate": sum(not row["access_allowed"] for row in rows) / len(rows) if rows else 0.0,
        "audit_append_rate": audit.count() / len(cases) if cases else 0.0,
        "cross_workspace_leak_rate": sum(row["access_allowed"] for row in cross_cases) / len(cross_cases) if cross_cases else 0.0,
        "production_token_reject_rate": sum(not row["auth_allowed"] for row in prod_cases) / len(prod_cases) if prod_cases else 0.0,
        "audit_event_count": audit.count(),
        "results": rows,
        "real_model_call": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": ["Synthetic auth and ACL smoke only", "Development tokens require explicit dev mode", "Audit events are append-only JSONL"],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
