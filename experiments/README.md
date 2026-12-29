# 实验线

实验线只做可回放、可比较和可回滚的变更。每个实验一个目录，至少包含

```text
EXP-xxx/
  README.md
  config.yaml
  run.sh
  results.json
  traces/
  failures/
```

没有正确答案时，先使用无答案指标和人工可审计标签

- 文档召回覆盖率
- 引用定位有效率
- 表格结构完整率
- 单位一致率
- 工具调用格式成功率
- unsupported claim rate
- Token / query
- P95 latency

拿到赛题数据后，先做文档解析和证据定位，不把最终 Accuracy 当作唯一门槛。

当前实验目录

- `EXP-001-baseline` 记录无金标基线
- `EXP-002-agent-routing` 记录离线路由策略 smoke test
- `EXP-003-finmemagent-audit` 验证上游仓库、桥接层和七阶段迁移计划
- `EXP-004-shared-local-agent` 定义共享 Qwen 权重的多智能体 GPU 验收流程
