# PR-002 FinMemAgent bridge

## 目的

把用户现有的 FinMemAgent 代码作为只读问题基线纳入重构，同时用全新的 LangGraph、消息契约和上下文压缩实现生产运行时。

## 分支

`refactor/native-agent-runtime`

## 变更

- 记录上游仓库地址和基线 commit
- 增加 `FinMemAgentBridge`，只提供健康检查和 dry-run 迁移计划
- 增加 `ContextCompressor`，统一表格原子性、跨文档覆盖、父块回填和 Token 预算
- 增加 `MultiAgentCoordinator`，用类型化 handoff 消息协调七个逻辑 Agent
- 增加 `/v1/upstream/finmemagent/health`
- 增加 `/v1/upstream/finmemagent/plan`
- 增加上游能力审计和 LangGraph 节点迁移表
- 保留证据质量门，低支持分结果不会进入 Synthesizer

## 验收

- 顶层代码不导入或执行上游 Pipeline
- 未准备索引或模型服务时不触发真实模型调用
- dry-run 能返回完整的 Agent 节点映射
- 原始 FinMemAgent 历史保留在本项目 `main`，只读审计通过当前主仓库根目录完成
- 顶层工程不追踪原始数据、索引、模型权重和运行输出
