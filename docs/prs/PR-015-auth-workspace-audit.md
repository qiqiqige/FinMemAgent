# PR-015 认证、Workspace 隔离、文档权限和审计日志

## 背景

现有 API 缺少统一的身份、workspace membership、文档 ACL 和安全审计契约，跨租户访问无法在路由边界稳定拒绝。

## 目标和架构变化

- 新增 Principal、WorkspaceMember、DocumentPermission、AuthDecision 和 AccessDecision。
- 新增开发/OIDC 兼容 token provider，生产模式检查 issuer、签名、过期时间和 scope。
- 新增 FastAPI bearer dependency、workspace header 校验和 append-only AuditLog JSONL sink。
- workspace 和文档 ACL 默认 deny，跨 workspace 与 inactive member 请求保留拒绝原因。

## 测试与限制

- smoke 覆盖 admin、member、inactive、跨 workspace、无 token 和 dev mode off。
- 认证、ACL、provider、audit 测试共 `14 passed`。`PyJWT>=2.8` 已加入 `requirements.txt` 和 `pyproject.toml`。
- 未测准确率、QPS、P95 和 GPU 指标保持 `null`。
- 当前默认提供本地 token provider 和 JSONL 审计 sink，生产 OIDC issuer、密钥管理和数据库审计 sink 仍需部署配置。

## 回滚

关闭 `AUTH_ENFORCEMENT=0` 只用于本地开发回放，移除 dependency 注入即可回滚，审计历史文件保留。
