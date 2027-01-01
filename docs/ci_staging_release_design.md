# CI、镜像发布、Staging、远程 API 配置和回滚顶层设计

## 1. 范围

EXP-021 建立可审计的 CI 与发布骨架。包含 Python test/lint/contract job、Docker image build metadata、staging env template、remote API config validation、health gate、release manifest 和 rollback script。脚本默认 dry-run，不推送镜像、不访问真实远程 API、不修改生产。

## 2. 输入和输出

- `ReleaseManifest`：git SHA、image ref/digest、schema version、config fingerprint、artifact versions、created_at。
- `StagingConfig`：API base URL、model endpoint、observability endpoint、health timeout、secret refs，禁止明文 key。
- `DeployPlan`：environment、manifest、preflight checks、migration gate、rollback target。
- `RollbackResult`：previous/current manifest、changed pointer、reason、dry_run/execute flags。

## 3. 失败边界

- CI test/lint/contract 失败禁止 release manifest 标记 ready。
- Docker image 只能用 digest 或 immutable tag，禁止 latest 作为 production target。
- staging config 缺 endpoint、secret ref、health timeout 或含疑似 key 时拒绝。
- 远程 API health gate 失败不能 activate，rollback 只改 release pointer，不删除历史。
- 所有脚本支持 `DRY_RUN=1`，默认不推送、不部署、不 force push。

## 4. 验收标准

- 单测覆盖 config redaction/validation、manifest fingerprint、health gate、staging preflight、rollback pointer 和 immutable image ref。
- smoke 至少包含 valid staging config、missing secret、latest tag reject、health failure block、dry-run rollback。
- 报告 `ci_checks_pass_rate`、`config_validation_rate`、`immutable_image_rate`、`health_gate_block_rate`、`rollback_pointer_rate`、`no_external_side_effect_rate`，准确率/QPS/GPU 未测保持 null。

## 5. 回滚

release pointer 回到上一份 manifest，保留历史和日志。删除 staging 部署由外部平台执行，仓库脚本不删除用户数据或远程镜像。
