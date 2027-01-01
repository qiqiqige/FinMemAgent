# Secret Manager、API 限流、请求取消和超时治理顶层设计

## 1. 范围

EXP-017 建立请求生命周期治理模块。它提供 secret provider 抽象、按 workspace/subject/route 的 token bucket 限流、request deadline/cancellation token、工具调用超时和统一错误码。默认使用环境变量和进程内实现，生产可替换 Vault/KMS、Redis limiter 和分布式 cancellation sink。

## 2. 输入契约

- `SecretRef`：名称、版本、用途和 required flag。secret 值不能进入日志、trace 或 Git。
- `RateLimitKey`：workspace_id、subject、route、cost_units、timestamp。
- `RequestContext`：request_id、deadline、cancelled、workspace、subject、route。
- `TimeoutPolicy`：route/agent/tool 的 timeout、grace period、max retries、backoff。

## 3. 输出契约

- `SecretValue`：value、version、source、expires_at，序列化时只输出 metadata。
- `RateLimitDecision`：allowed、remaining、reset_at、retry_after、reason。
- `CancellationDecision`：cancelled、reason、deadline_exceeded。
- `GovernanceError`：稳定 code、HTTP status、retryable、request_id。

## 4. 处理和失败边界

- secret 缺失、过期或 production 下使用明文 dev fallback 必须拒绝。API key 只从环境/secret provider 读取。
- 限流 deny-by-default，Redis 不可用时按配置选择 fail-closed 或受限本地 fallback，结果必须记录原因。
- deadline 一旦到期不可延长。取消信号要向 Agent、retrieval、模型调用和文档解析传递。
- retry 只针对标记为 retryable 的网络/服务错误，不能重试鉴权失败、参数错误或 evidence gate 失败。
- 不记录 secret 原文，错误和审计只能带 secret name/version。

## 5. 验收标准

- 单测覆盖 env/secret provider、脱敏、missing/expired、token bucket burst/refill、workspace isolation、deadline、explicit cancel、retry policy 和错误码。
- smoke 至少包含 secret missing、rate limit 触发、cancelled request、deadline exceeded、retryable 与 non-retryable 分流。
- 报告 `secret_resolution_success_rate`、`secret_redaction_pass_rate`、`rate_limit_deny_rate`、`workspace_key_isolation_rate`、`cancel_propagation_rate`、`deadline_enforcement_rate`、`retry_policy_correctness`，准确率/QPS/GPU 未测保持 null。

## 6. 回滚

关闭 `REQUEST_GOVERNANCE_ENFORCEMENT=0` 只允许本地 smoke。生产不能关闭鉴权和 secret redaction。模块独立于业务路由，回滚只移除 middleware 注入并保留错误审计。
