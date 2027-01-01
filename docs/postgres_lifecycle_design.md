# PostgreSQL Migration、备份、恢复和数据删除顶层设计

## 1. 范围

EXP-018 为 checkpoint、session、audit 和 registry 元数据建立 PostgreSQL 生命周期契约。实现 migration manifest、schema version、备份 manifest、恢复前校验、删除 tombstone、workspace retention 和 dry-run replay。真实数据库连接由部署配置控制，smoke 可使用 fake adapter。

## 2. 输入契约

- `MigrationSpec`：version、checksum、dependencies、up/down SQL、destructive flag。
- `BackupManifest`：backup_id、source_db、schema_version、created_at、object storage URI、sha256、size、retention_until、encryption_ref。
- `RestoreRequest`：backup_id、target_db、expected_schema、dry_run、allow_destructive。
- `DeletionRequest`：workspace_id、subject、resource ids、reason、requested_at、legal_hold。

## 3. 输出契约

- `MigrationPlan`：current/target version、ordered migrations、blocked reasons、destructive steps。
- `BackupResult`：manifest、verified、redacted metadata、retention status。
- `RestoreResult`：preflight、schema compatibility、dry_run/execute flags、rollback point。
- `DeletionResult`：tombstoned resources、purged resources、blocked legal hold、audit event ids。

## 4. 失败边界

- migration checksum drift、缺依赖、降级版本和 destructive migration 默认阻止执行。
- backup 缺 sha/encryption/retention metadata 不能被标记 verified。
- restore 只能写入显式 target，schema 不兼容或 checksum 不一致必须停止。
- legal hold、跨 workspace 删除和缺少审计理由必须拒绝。删除先 tombstone，purge 需要 retention 到期和二次确认。
- 所有数据库 credentials 只从 SecretProvider 读取，不进 manifest 或日志。

## 5. 验收标准

- 单测覆盖 migration ordering/checksum/drift、backup verification、restore dry-run/rollback、retention、legal hold、workspace isolation 和 tombstone idempotency。
- smoke 至少包含正常 migration、checksum drift、verified backup、schema mismatch restore、legal hold block 和二次删除。
- 报告 `migration_plan_valid_rate`、`checksum_drift_block_rate`、`backup_verify_rate`、`restore_preflight_block_rate`、`deletion_tombstone_rate`、`legal_hold_block_rate`、`cross_workspace_delete_leak_rate`，准确率/QPS/GPU 未测保持 null。

## 6. 回滚

migration 通过 down/rollback point 回退，restore 失败不修改 target。删除流程只能从 tombstone 恢复，禁止绕过审计直接物理删除。模块不改变默认数据库，直到显式启用 lifecycle enforcement。
