# Phoenix/Langfuse 生产认证、采样和告警顶层设计

## 1. 范围

EXP-020 为 trace exporter 增加生产认证、字段脱敏、采样策略、队列/重试和告警规则。现有 Phoenix/Langfuse OTLP 接口保持兼容，生产 endpoint 和 keys 只由 SecretProvider 注入。

## 2. 输入和输出

- `ObservabilityConfig`：provider、endpoint、auth secret refs、sample rate、tail-sample rules、queue size、retry policy、environment。
- `TraceEnvelope`：trace/span id、workspace、agent role、latency、token usage、evidence quality、error code、sensitive fields。
- `AlertRule`：metric、window、threshold、severity、dedupe key、route。
- `ExportResult`：accepted、sampled、redacted、queued、retryable、reason。

## 3. 失败边界

- 生产模式缺 endpoint、auth key 或 TLS 校验失败时 exporter 健康状态为 degraded，不能把 secret 写入 span。
- workspace/document text、Authorization、API keys、raw prompts 默认脱敏。evidence_id 和 locator 可保留。
- head sampling 只用于低价值成功 trace，error、unsupported claim、scope leak、latency P95 超阈值强制 tail sample。
- exporter 队列满时按配置 drop low-priority spans，error/audit spans fail-closed 进入本地 durable buffer。
- 告警去重和冷却窗口防止重复通知。exporter 失败不能阻塞用户主请求。

## 4. 验收标准

- 单测覆盖 auth missing、redaction、head/tail sampling、queue overflow、retry/backoff、degraded health、alert threshold/dedup。
- smoke 覆盖 Phoenix/Langfuse config、错误强制采样、敏感字段清除、export failure 不阻塞主链路、告警触发。
- 报告 `auth_configured_rate`、`redaction_pass_rate`、`error_tail_sample_rate`、`low_value_drop_rate`、`exporter_non_blocking_rate`、`alert_dedup_rate`、`degraded_health_detection_rate`，准确率/QPS/GPU 未测保持 null。

## 5. 回滚

关闭 `OBSERVABILITY_EXPORT_ENABLED=0` 回到本地 trace。保留本地脱敏日志，不删除审计和 error span。生产不允许以关闭 redaction 代替修复 exporter 配置。
