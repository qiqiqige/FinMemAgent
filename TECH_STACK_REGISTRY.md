# FinMemAgent Native Runtime 技术栈

| 组件 | 用途 | 当前状态 |
| --- | --- | --- |
| FinMemAgent Git history | 原始主仓库、赛事基线和回归测试 | `origin/main` HEAD 保留 |
| LangGraph | Agent 状态图和质量门 | 已接入 `backend/app/graph` |
| LangChain / OpenAI-compatible client | 工具与模型协议适配 | 已接入，模型调用由环境变量控制 |
| Pydantic | Agent handoff、API、文档和工具 schema | 已接入 |
| FastAPI / Uvicorn | API 网关和服务健康检查 | 已接入 |
| PyMuPDF | PDF 页码、文本和坐标解析 | 已接入 |
| BM25 风格 lexical index | 可解释检索、文档过滤、选项级查询 | 已接入，无模型依赖 |
| Qdrant / PostgreSQL / Redis | 生产检索、checkpoint 和缓存基础设施 | Qdrant 本地/服务端持久化、PostgresSaver 和 Redis retrieval cache 已接入 |
| Phoenix / Langfuse | trace 和评测观测 | OTLP exporter 已接入，按环境变量启用 |
| Qwen3-0.6B + Transformers | 共享本地模型 endpoint | `backend/app/transformers_server.py` 已接入，逻辑 Agent 共享一个进程 |
| TRL / PEFT / DPO / GRPO | 工具路由和停止策略训练 | 奖励与轨迹契约已接入，训练未虚构完成 |

赛事数据和 DeepSeek 逐题结果保留在用户本地的 `public_dataset_upload/`，不写入 Git。模型权重、API Key、索引产物和运行目录均不提交。
