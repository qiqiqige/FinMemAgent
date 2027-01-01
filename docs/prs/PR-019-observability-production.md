# PR-019 Phoenix/Langfuse 生产认证、采样和告警

## 背景

现有 trace exporter 缺少生产认证、敏感字段脱敏、tail sampling、队列保护和告警去重。

## 实现

- `production_exporter.py` 提供 Phoenix/Langfuse 配置、secret reference、TraceEnvelope redaction、error/scope/latency tail sampling 和 degraded health。
- `export_queue.py` 提供 bounded queue、低优先级丢弃、error durable buffer、retry/backoff 和非阻塞 export。
- `alerting.py` 提供阈值告警、dedupe key 和 cooldown。
- EXP-020 使用合成 smoke，不访问远程 exporter endpoint。

## 验收

- 测试覆盖 auth/config、redaction、tail sample、queue overflow、durable error、alert trigger/dedup。
- 三组目标测试共 `12 passed`。smoke 中 auth、redaction、error tail sample、低价值丢弃、非阻塞、告警触发/去重和 degraded health 均为 1.0。
- 三组 observability 目标测试共 `12 passed`。
- smoke 报告认证配置、脱敏、error sampling、低价值丢弃、非阻塞 export、告警去重和 degraded health，准确率、QPS、P95 和 GPU 指标保持 `null`。

## 限制和回滚

生产 Phoenix/Langfuse endpoint、secret provider 和告警通知通道仍需部署配置。关闭 `OBSERVABILITY_EXPORT_ENABLED=0` 回到本地 trace，保留脱敏日志和 error buffer。
