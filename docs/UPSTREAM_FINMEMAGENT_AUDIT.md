# 上游 FinMemAgent 审计

## 事实基线

- GitHub：`https://github.com/qiqiqige/FinMemAgent`
- 主仓库 HEAD：`90437b158f064851ec1ff5a8fb312e33072ff424`
- 本地 Git 状态：根目录是同一仓库，远程 `origin` 指向原始地址
- 关键上游目录：`agent/preprocess`、`agent/index`、`agent/retrieve`、`agent/reasoning`、`agent/memory`、`agent/evaluation`

## 迁移内容

父子分块、子块精准召回、按需父块回填、表格结构恢复和跨页关系、跨文档召回、选项级检索、原子事实绑定、贪心证据选择、分层记忆、动态 Token 预算、证据覆盖和低质量结果回退已映射到新模块

- `backend/app/document` 保存页、坐标、表格、父子块和文件哈希
- `backend/app/retrieval` 使用可解释 BM25 风格索引、文档过滤和选项级查询
- `backend/app/compression` 统一表格原子聚合、事实覆盖、文档多样性、父块回填和预算硬限制
- `backend/app/agents` 通过 Pydantic handoff 消息表达角色契约
- `backend/app/graph` 通过 LangGraph 连接 Planner、检索、表格分析、验证和综合

## 不能迁移为生产事实的内容

赛事 README 中的 87 分是版本级总分锚点。它不能推断逐题金标，也不等价于当前平台准确率。DeepSeek 逐题结果是弱标签，需要保留 source、confidence、is_training_gold 和 eligibility。没有人工复核时只报告引用、结构、覆盖、成本和延迟代理指标。

## 运行边界

`FinMemAgentBridge` 仅做 read-only health 和 dry-run plan。新运行时不会把旧 `PipelineService` 作为工具调用，也不会导入旧服务状态。原项目的历史、代码和测试仍留在同一 Git 主仓库中。
