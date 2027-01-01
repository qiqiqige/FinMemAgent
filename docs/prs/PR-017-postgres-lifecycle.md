# PR-017 PostgreSQL Migration、备份、恢复和数据删除策略

## 背景

checkpoint、session、audit 和 registry 元数据需要可审计的 schema 迁移、备份恢复和删除生命周期。

## 实现

- `postgres_lifecycle.py` 提供 migration dependency ordering、checksum drift、destructive block、backup verification、redacted manifest 和 restore preflight。
- `data_retention.py` 提供 workspace-scoped tombstone、retention、legal hold、跨 workspace delete block 和 append-only audit metadata。
- EXP-018 使用 fake adapter smoke，不连接真实 PostgreSQL，不报告 RPO/RTO。

## 验收

- 目标测试覆盖 migration、backup、restore、tombstone、legal hold 和 workspace isolation。
- 目标测试 `9 passed`。smoke 的 migration/backup/restore/deletion 质量门均为 1.0，跨 workspace 删除泄漏率为 0。
- smoke 结果中的准确率、QPS、P95 和 GPU 指标保持 `null`。

## 限制与回滚

真实 migration runner、object storage backup、PostgreSQL restore 和在线删除任务仍需部署接入。关闭 lifecycle enforcement 可回到现有 checkpoint 行为，历史 tombstone 和 audit metadata 保留。
