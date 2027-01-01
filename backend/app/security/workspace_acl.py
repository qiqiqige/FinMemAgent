"""Workspace membership and document ACL enforcement."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Optional

from .auth_contracts import AccessDecision, DocumentPermission, Principal, WorkspaceMember


@dataclass
class WorkspaceACL:
    """In-memory ACL store used by the API dependency and unit tests."""

    def __init__(self, members: Iterable[WorkspaceMember] = (), permissions: Iterable[DocumentPermission] = ()) -> None:
        self._members: Dict[tuple[str, str], WorkspaceMember] = {}
        self._permissions: list[DocumentPermission] = []
        for member in members:
            self.add_member(member)
        for permission in permissions:
            self.add_permission(permission)

    def add_member(self, member: WorkspaceMember) -> WorkspaceMember:
        self._members[(member.workspace_id, member.subject)] = member
        return member

    def add_permission(self, permission: DocumentPermission) -> DocumentPermission:
        self._permissions.append(permission)
        return permission

    def member(self, workspace_id: str, subject: str) -> Optional[WorkspaceMember]:
        return self._members.get((workspace_id, subject))

    def authorize_workspace(self, principal: Optional[Principal], workspace_id: str, action: str = "read") -> AccessDecision:
        workspace_id = str(workspace_id or "")
        action = str(action or "read").lower()
        if principal is None or not principal.subject:
            return AccessDecision(False, action, "workspace", workspace_id, workspace_id, "missing_principal")
        if workspace_id not in principal.workspace_ids:
            return AccessDecision(False, action, "workspace", workspace_id, workspace_id, "workspace_not_in_token")
        member = self.member(workspace_id, principal.subject)
        if member is None:
            return AccessDecision(False, action, "workspace", workspace_id, workspace_id, "membership_missing")
        if member.status != "active":
            return AccessDecision(False, action, "workspace", workspace_id, workspace_id, "membership_inactive")
        if action not in {"read", "write", "share", "admin"}:
            return AccessDecision(False, action, "workspace", workspace_id, workspace_id, "unknown_action")
        if action in {"write", "share", "admin"} and member.role not in {"owner", "admin"}:
            return AccessDecision(False, action, "workspace", workspace_id, workspace_id, "role_denied")
        return AccessDecision(True, action, "workspace", workspace_id, workspace_id, "workspace_member")

    def authorize_document(self, principal: Optional[Principal], doc_id: str, workspace_id: str, action: str = "read") -> AccessDecision:
        workspace_decision = self.authorize_workspace(principal, workspace_id, "read")
        action = str(action or "read").lower()
        if not workspace_decision.allowed:
            return AccessDecision(False, action, "document", str(doc_id), str(workspace_id), workspace_decision.reason)
        member = self.member(workspace_id, principal.subject) if principal else None
        candidates = [
            rule
            for rule in self._permissions
            if rule.doc_id == doc_id
            and rule.workspace_id == workspace_id
            and principal
            and (
                rule.matches(principal, action)
                or (
                    member is not None
                    and rule.role
                    and rule.role == member.role
                    and ("*" in rule.actions or action in rule.actions)
                )
            )
        ]
        deny = next((rule for rule in candidates if rule.effect == "deny"), None)
        if deny:
            return AccessDecision(False, action, "document", str(doc_id), str(workspace_id), "acl_deny", deny)
        allow = next((rule for rule in candidates if rule.effect == "allow"), None)
        if allow:
            return AccessDecision(True, action, "document", str(doc_id), str(workspace_id), "acl_allow", allow)
        if member and member.role in {"owner", "admin"} and action in {"read", "write", "share"}:
            return AccessDecision(True, action, "document", str(doc_id), str(workspace_id), "workspace_admin")
        return AccessDecision(False, action, "document", str(doc_id), str(workspace_id), "acl_missing")

    check_workspace = authorize_workspace
    check_document = authorize_document


__all__ = ["WorkspaceACL"]
