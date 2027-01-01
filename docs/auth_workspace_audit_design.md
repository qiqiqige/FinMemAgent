# 认证、Workspace 隔离、文档权限和审计日志顶层设计

## 1. 范围

EXP-016 建立后端可测试的身份和租户边界。实现用户、workspace、成员角色、文档 ACL、请求身份解析和 append-only 审计事件契约。默认使用本地开发 token provider，生产可替换为 OIDC/JWT issuer，不能把开发 token 当作生产认证。

## 2. 输入契约

- `Principal`：subject、workspace_ids、roles、scopes、issuer、token_id。
- `WorkspaceMember`：workspace_id、subject、role、status、created_at。
- `DocumentPermission`：doc_id、workspace_id、subject/role、actions、effect、version。
- `AuditEvent`：event_id、timestamp、subject、workspace_id、action、resource_type/id、decision、reason、request_id、metadata。

所有文档、会话、trace、上传和 Agent invoke 请求必须携带 workspace context。缺少身份、workspace 不匹配、成员 inactive 或 ACL deny 必须显式拒绝。

## 3. 输出契约

- `AuthDecision`：allowed、principal、reason、required_scope。
- `AccessDecision`：allowed、action、resource、matched_rule、reason。
- `AuditLog`：append-only JSONL/可替换数据库 sink，支持按 workspace、subject、request_id 查询，禁止更新历史事件。
- FastAPI dependency 可以从 `Authorization: Bearer` 解析 principal，并将 workspace context 注入路由。

## 4. 失败边界

- 开发 token 只在 `AUTH_MODE=dev` 显式开启时可用，生产模式拒绝未验证 issuer/signature 的 token。
- workspace 不来自用户可随意提交的 body 字段，必须从 principal 的 membership 和服务器端 context 校验。
- deny-by-default。文档 owner、workspace admin 和显式 read/write/share 权限分别可审计。
- 审计写入失败时，敏感操作返回失败并记录本地错误，不能静默丢失安全事件。

## 5. 验收标准

- 单测覆盖 bearer 解析、issuer/过期/签名边界、workspace membership、ACL allow/deny、跨 workspace 隔离、审计 append-only 和查询过滤。
- smoke 至少包含 admin、member、inactive member、跨 workspace doc、无 token 和 dev mode off。
- 报告 `auth_allow_rate`、`workspace_isolation_rate`、`acl_deny_rate`、`audit_append_rate`、`cross_workspace_leak_rate`、`production_token_reject_rate`，准确率/QPS/GPU 未测保持 null。

## 6. 回滚

关闭 `AUTH_ENFORCEMENT=0` 只允许本地开发测试，生产配置不得关闭。模块独立于现有 Agent 路由，回滚是移除 dependency 注入并保留审计文件，不删除历史安全事件。
