# PR-003 Native Agent runtime

## 目的

把赛事中的上下文压缩思想重新实现为 FinGraph Insight 的基础能力，并建立真正由 LangGraph、类型化 handoff 和共享本地模型服务组成的多智能体运行时。

## 变更

- 新增 `ContextCompressor`，处理表格原子性、父块回填、跨文档覆盖和 Token 预算
- 新增七角色逻辑 Agent 和 `AgentMessage` handoff 契约
- 新增共享 Qwen endpoint 的角色路由器
- 新增无金标评测和 DeepSeek 弱标签导入策略
- 上游 FinMemAgent 改为只读审计边界，不导入或执行旧 Pipeline
- 新增 GPU 主机部署脚本和 EXP-004 验收流程

## 验收

- 全量测试 `303 passed, 13 skipped, 2 warnings`
- `/v1/agents/manifest`、逻辑 Agent dry-run、`/v1/chat`、`/v1/model/health` 和 trace 可回放
- 当前环境真实检测到 NVIDIA GeForce RTX 4060 Laptop GPU，vLLM Windows 构建仍被长路径错误阻塞
- 没有逐题答案时不把弱标签写成训练金标
