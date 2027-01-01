# Qdrant、Redis、PostgreSQL 连接池和故障注入顶层设计

## 1. 范围

EXP-019 为三类基础设施增加统一连接池配置、租约、健康检查、故障分类和可控注入。实现优先提供协议适配器和 fake backend，真实 Qdrant/Redis/PostgreSQL 仍由部署 URL 决定。

## 2. 输入和输出

- `PoolConfig`：backend、min/max size、acquire timeout、idle timeout、health interval、fail mode。
- `ConnectionLease`：backend、connection id、acquired_at、released、request_id。
- `HealthReport`：configured、reachable、pool_size、in_use、last_error、degraded。
- `FaultSpec`：backend、operation、failure code、remaining calls、latency injection、scope。
- `FaultResult`：injected、operation、error code、retryable、request_id。

## 3. 失败边界

- pool exhaustion 在 acquire timeout 后显式失败，不能无限等待。
- Redis cache 可按配置 fail-open，Qdrant/PostgreSQL 写入默认 fail-closed。读取降级必须记录 degraded 状态。
- fault injection 只在 `ENABLE_FAULT_INJECTION=1` 或测试 fake backend 下生效，生产默认关闭。
- 健康检查只返回 backend metadata，不能泄露 URI、密码或连接字符串。
- 连接释放必须幂等，异常和取消路径都要归还租约。

## 4. 验收标准

- 单测覆盖 acquire/release、pool exhaustion、health degraded、backend-specific fail mode、fault count/latency、release on cancellation 和 secret redaction。
- smoke 至少包含三类 backend healthy、pool exhausted、Redis fail-open、Qdrant/PostgreSQL fail-closed、fault injection 后恢复。
- 报告 `pool_acquire_success_rate`、`pool_release_idempotent_rate`、`health_degraded_detection_rate`、`fail_mode_correctness`、`fault_injection_recovery_rate`、`secret_redaction_pass_rate`，准确率/QPS/GPU 未测保持 null。

## 5. 回滚

关闭 `INFRA_POOL_ENFORCEMENT=0` 和 `ENABLE_FAULT_INJECTION=0` 回到现有客户端。历史健康和故障报告保留，真实服务连接不被 smoke 自动修改。
