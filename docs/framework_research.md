# GitHub Agent 技术调研与选型

检索时间：2026-12-28。GitHub Star 只作为热度信号，不能替代许可证、版本稳定性、安全性和团队维护能力的判断。

| 项目 | GitHub 信号 | 核心能力 | 本项目决策 |
| --- | --- | --- | --- |
| LangGraph | 约 4.6 万 Star | 长运行、有状态、持久化、人工介入、确定性节点和 Agent 节点混合 | **主编排层**。JD 明确提到 LangGraph，且适合金融场景的受控流程 |
| LangChain | LangGraph 上层生态 | 模型、提示词、工具和检索抽象 | **模型与工具适配层**。保持可替换，不让抽象掩盖状态机 |
| Deep Agents | 约 3.2 万 Star | 基于 LangGraph 的长任务 Agent Harness、子 Agent、文件系统、上下文管理 | 作为长任务实验分支，首版仍直接掌握 LangGraph 状态 |
| LlamaIndex | 约 5.3 万 Star | 文档处理、RAG、Agent、多 Agent 和向量库整合 | 可比较其文档工作流，核心运行时不与 LangGraph 重叠 |
| CrewAI | 约 6.2 万 Star | 角色化多 Agent 和流程编排 | 用作设计对照，不作为首版核心，金融证据链需要更显式的状态和权限 |
| PydanticAI | 近期增长快 | 类型安全 Agent Loop、结构化输出、依赖注入和持久化能力 | 选其类型安全思想。工具 schema 直接用 Pydantic |
| smolagents | 约 3.1 万 Star | 轻量 Code Agent，支持多模型和 MCP 工具 | 用于小实验，不允许未经沙箱的代码执行进入金融生产路径 |
| MCP | 官方协议生态 | 以标准方式连接模型应用、数据源和工具 | 作为外部工具接入协议。内部工具仍走权限注册表 |
| Microsoft Agent Framework | Semantic Kernel / AutoGen 后继方向 | 企业级多 Agent、类型、遥测、会话和工作流 | 作为企业生态备选。当前项目主线保留 LangGraph，减少多套运行时并存 |
| Langfuse / Phoenix | 约 3.9 万 Star / Phoenix 开源平台 | Trace、评测、提示版本、人审反馈和实验对比 | 选择其一接入。首版用 Phoenix 的开源本地观测，保留 Langfuse 适配层 |
| Docling / MinerU | Docling 文档解析，MinerU 约 8.4 万 Star | PDF 版面、表格、OCR、结构化 Markdown/JSON | 解析层优先评测 MinerU 与 Docling，保留 PyMuPDF 坐标回退 |
| Qdrant | 约 3.6 万 Star | 向量检索、payload 过滤、混合搜索 | 作为向量索引候选。中小规模可先用 pgvector |
| TRL | 约 2.0 万 Star | SFT、DPO、GRPO、AsyncGRPO 和 PEFT | Agentic RL 训练入口，先做离线轨迹和奖励回放 |

## 选型结论

首版技术栈固定为

```text
LangGraph + LangChain adapters + Pydantic tools
Docling/MinerU + PyMuPDF fallback
BM25 + dense retrieval + Qdrant or pgvector + reranker
FastAPI + SSE/WebSocket + React/Next.js frontend
PostgreSQL checkpoint + Redis cache + MinIO/S3
Phoenix or Langfuse + OpenTelemetry
vLLM OpenAI-compatible endpoint + Qwen configurable model
TRL/PEFT for offline preference and Agentic RL experiments
```

### 关于 AutoGen

新项目不把 AutoGen 作为主依赖。GitHub 当前页面显示原仓库已归档并指向 Microsoft Agent Framework，因此这里把它保留为迁移和对照资料，而不把它写进核心生产栈。

### 关于多智能体数量

多智能体不是把一个问答拆成很多聊天窗口。每个 Agent 必须有清晰输入、输出、工具权限和失败边界。首版只保留 Planner、Retriever、Table Analyst、Verifier 和 Synthesizer 五个必要角色，避免角色泛化造成额外 Token 和调试成本。
