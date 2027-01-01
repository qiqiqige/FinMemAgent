# PR-016 Secret Manager、API 限流、请求取消和超时治理

## 背景

现有服务需要统一处理 secret 读取、请求预算、取消信号和超时，避免 API key 泄漏以及无界重试。

## 目标和实现

- 新增环境/内存 SecretProvider、SecretRef、过期检查和递归 redaction。
- 新增按 workspace、subject、route 隔离的 token bucket limiter，支持 backend unavailable 的 fail-closed/open 策略。
- 新增 RequestContext、CancellationToken、deadline propagation、TimeoutPolicy 和 retryable 错误码。
- 新增 EXP-017 合成 smoke 和单测。

## 验收

- smoke 覆盖 secret present/missing、redaction、rate limit、workspace key isolation、cancel、deadline、retryable/non-retryable。
- 联合目标测试 `13 passed`，smoke 记录 secret success/redaction/cancel/deadline/retry correctness 为 1.0，限流拒绝率为 0.3333。
- 准确率、QPS、P95 和 GPU 指标保持 `null`。

## 回滚

本模块通过 `REQUEST_GOVERNANCE_ENFORCEMENT` 控制注入，保留错误和 secret metadata 审计。生产不应关闭 secret redaction。
