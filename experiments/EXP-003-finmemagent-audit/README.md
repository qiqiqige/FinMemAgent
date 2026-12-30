# EXP-003 FinMemAgent 上游桥接审计

## 目标

验证顶层工程能只读识别上游仓库、读取固定 commit、生成新架构的多 Agent 迁移计划，并确认不会把旧 Pipeline 作为插件执行。

## 运行

```bash
bash experiments/EXP-003-finmemagent-audit/run.sh
```

该实验是离线 smoke test，不上传文档，不调用远程模型，也不产生金融问答正确率。

## 通过条件

- 原始仓库根目录存在且当前 Git commit 可读取
- 上游 Pipeline 和 Retriever 源文件可被审计
- dry-run 计划至少包含 Planner、Retriever、Verifier 和 Synthesizer
- `runtime_policy=read_only_baseline` 时不尝试真实推理
