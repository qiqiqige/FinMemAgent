# How-Agentic 到财报智链的映射

用户提供的 How-Agentic 教程可按“基础闭环 → 专题深化 → Infra”落到本项目。这里不复制教程代码，而是把同一条学习链路映射到金融文档场景。

| How-Agentic 主题 | 财报智链落点 | 可展示产出 |
| --- | --- | --- |
| Agent Loop | LangGraph `planner → retrieval → table → verifier → synthesis` | 节点状态、路由和中断回放 |
| Harness、工具与执行 | Pydantic 工具、ToolRegistry、MCP 适配、超时、幂等和权限 | 工具 manifest、失败重试、审计日志 |
| 上下文管理 | BudgetLedger、父块回填、记忆分层、候选证据贪心选择 | Token 账本和压缩消融 |
| RAG 与 Memory | BM25/向量/RRF、文档平衡、原文 locator、跨会话偏好 | Recall@K、引用精度和回读链路 |
| 多智能体协作 | Planner、Retriever、Table Analyst、Verifier、Synthesizer | 角色边界、输入输出契约和状态图 |
| 自进化 | 失败 trace 自动入集、提示词版本、回归门禁 | 失败样例→实验→上线的闭环 |
| Agentic RL | 工具选择和停止策略的轨迹、受约束奖励、DPO/GRPO | 固定金标上的策略对照 |
| Agent Infra | FastAPI、SSE、Postgres checkpoint、Redis、对象存储、观测 | Docker Compose、健康检查和故障演练 |

## 建议的学习和开发顺序

1. 用现有赛事数据把一个问题完整跑通，先保留原文引用和 Token 账本。
2. 把一次性脚本拆成 LangGraph 节点，先使用确定性检索和规则质量门。
3. 接入类型化工具和多轮 checkpoint，模拟工具超时、证据冲突和预算耗尽。
4. 加入前端证据面板和 Phoenix/Langfuse trace，做到每一步可以回放。
5. 固定金标集以后，再做 DPO/GRPO 的离线策略实验，先 shadow mode，后灰度。

## 面试演示顺序

以一个跨年报研发投入比较问题为例

1. 上传两份年报并展示解析后的章节和表格索引。
2. 展示 Planner 识别公司、年度和指标，并拆出两个待验证事实。
3. 展示逐文档召回和 RRF 合并，说明为什么保留两家公司证据。
4. 展示 Table Analyst 的单位对齐和计算工具调用。
5. 展示 Verifier 对每个结论绑定页码、表格行列和原文。
6. 展示 Token 预算、失败重试和最终回答。
7. 打开评测页，对比固定 Top-K、规则预算和 RL 路由三组实验。
