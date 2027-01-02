# PR-020 CI、镜像发布、Staging 与回滚

## 背景

当前服务已有 Docker 镜像和后端测试，但缺少发布前置契约、staging 配置校验、健康门、不可变镜像检查和可回滚的 release pointer。发布流程需要保留 dry-run，避免测试或审计操作产生外部副作用。

## 目标

- 在 CI 中执行测试和 release 模块编译检查
- 只允许带版本或 digest 的镜像引用，拒绝 `latest`
- 对 staging API、模型、观测端点和 secret reference 做配置校验与脱敏
- 健康检查和迁移门失败时拒绝激活
- 提供默认 dry-run 的本地 pointer rollback
- 通过手动 workflow 和 tag workflow 提供受控的 GHCR 镜像发布入口

## 架构变化

- `backend/app/release/release_contracts.py` 提供 manifest、deploy plan、health gate 和基础 rollback contract
- `backend/app/release/staging_config.py` 提供配置校验和安全输出
- `backend/app/release/rollback.py` 提供 append-only history、原子 active pointer、dry-run 和 rollback
- `scripts/release_preflight.py` 校验镜像引用
- `scripts/rollback_release.py` 默认只预览回滚，`--execute` 才写本地指针
- `.github/workflows/ci.yml` 增加自动测试入口，`.github/workflows/release.yml` 提供 tag/manual 发布与显式 staging hook
- `experiments/EXP-021-ci-staging-release` 提供可复现离线 smoke 和结果文件

## 实验配置和结果

- 配置：`experiments/EXP-021-ci-staging-release/config.yaml`
- runner：`experiments/EXP-021-ci-staging-release/run.py`
- 结果：`experiments/EXP-021-ci-staging-release/results/smoke-report.json`
- 所有 release gate、回滚和脱敏 smoke 指标为 `1.0`
- `real_ci=false`、`real_registry_push=false`、`real_staging_deploy=false`
- `accuracy`、`qps`、`p95_latency_ms`、`gpu_deployment` 保持 `null`

## 测试结果

- 发布契约和回滚目标测试通过
- EXP-021 专项测试覆盖 CI 失败、latest 拒绝、健康失败、dry-run 无副作用和 secret redaction
- 合并前必须运行 `python -m pytest -q` 与 `python experiments/EXP-021-ci-staging-release/run.py`

## Token、性能与失败样例

本实验不调用模型，不采集 token、QPS 或 P95。失败样例包括 `manifest_not_ready`、`mutable_image_tag`、`health_failed:model`、`rollback_target_missing` 和 `rollback_target_unknown`。

## 回滚方式

代码回滚使用 Git revert。运行时回滚使用 `python scripts/rollback_release.py --root runtime/releases` 先预览，确认后增加 `--execute`。active pointer 外的 history 只追加，不删除历史事件。

## 尚未解决的问题

- 没有连接真实 GHCR、staging API、secret manager 或健康探针
- repository-specific staging deployment hook 仍需部署平台实现
- 镜像 digest 由 registry 返回后才可写入生产 manifest
- 数据库迁移和服务发布的编排需要在目标服务器上做一次真实演练
