# EXP-021 CI、镜像发布、Staging 与回滚

本实验验证发布前置检查、staging 配置脱敏、健康门、不可变镜像引用和 release pointer 回滚。

## 运行

```bash
python experiments/EXP-021-ci-staging-release/run.py
```

runner 只使用本地 fake manifest 和临时 release pointer，不连接远程 API、容器 registry、数据库或模型服务。真实发布由 `.github/workflows/release.yml` 通过人工触发，并要求显式的镜像引用和环境配置。

## 验收

- CI 失败或配置缺失时 staging preflight 必须拒绝
- `latest` 和无版本镜像引用必须拒绝
- 健康门失败时不得激活 release pointer
- rollback 默认 dry-run，执行模式只切换本地指针并保留 append-only history
- report 不包含 secret，真实外部副作用保持关闭

`accuracy`、`qps`、`p95_latency_ms`、`gpu_deployment` 不适用于本实验，保持 `null`。
