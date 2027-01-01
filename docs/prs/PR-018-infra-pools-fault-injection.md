# PR-018 Qdrant、Redis、PostgreSQL 连接池和故障注入

## 背景

现有基础设施客户端缺少统一的 bounded pool、租约释放、健康降级和故障注入契约，难以验证 Redis fail-open 与 Qdrant/PostgreSQL fail-closed 的行为。

## 实现

- `pool_governance.py` 提供 PoolConfig、PoolManager、ConnectionLease、health 和 pool exhaustion。
- `fault_injection.py` 提供有限次数 FaultSpec、backend failure classification、retryable code 和递归 metadata redaction。
- EXP-019 使用 fake backend smoke，不连接真实 Qdrant、Redis 或 PostgreSQL。

## 验收

- 测试覆盖健康租约、池耗尽、释放幂等、Redis fallback、Qdrant/PostgreSQL fail-closed、故障恢复和 secret redaction。
- 三组目标测试共 `11 passed`。smoke 的 pool acquire/release、health degraded、fail mode、fault recovery 和 secret redaction 指标均为 1.0。
- 准确率、QPS、P95 和 GPU 指标保持 `null`。

## 限制与回滚

真实连接池与 Redis/Qdrant/PostgreSQL client wiring 仍需部署接入。关闭 `INFRA_POOL_ENFORCEMENT=0` 和 `ENABLE_FAULT_INJECTION=0` 可回到现有客户端。
