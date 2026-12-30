# API 契约

## 服务

- `GET /health` 返回服务名、Git commit、索引块数量和模型调用开关。
- `GET /v1/agents/manifest` 返回七个角色的结构化契约。每个角色声明输入、输出、工具权限、Token 预算、失败边界和共享 endpoint 路由。
- `POST /v1/chat` 接收 query、doc_ids、候选证据、选项和 Token 预算，返回状态、答案、证据、页码引用、压缩统计、质量分和 trace。
- `POST /v1/documents` 接收 PDF、TXT、MD、HTML、DOCX 或 XLSX。解析器当前对 PDF 和文本类格式提供确定性结构恢复，其他格式会保留文件并返回解析警告。
- `GET /v1/documents` 返回本地解析产物清单。
- `GET /v1/sessions/{thread_id}/trace` 回放节点事件和 handoff 相关 trace。

## Agent 和工具

- `POST /v1/agents/{role}/invoke` 调用角色路由。`ENABLE_MODEL_CALLS=0` 时返回可审计 dry-run 消息，开启后才访问共享模型 endpoint。
- `GET /v1/tools` 返回 Pydantic 工具清单。
- `GET /v1/model/health` 访问 `/v1/models` 并报告 endpoint 状态、模型名和 Key 配置状态。
- `GET /v1/infra/health` 报告 PostgreSQL checkpoint、Redis、Qdrant 和观测端点的配置与驱动可用性。该接口不把 URL 存在误报为远程服务健康。
- `GET /v1/observability/health` 返回 Phoenix 或 Langfuse OTLP exporter 的启用状态和配置错误。

## 评测和 RL

- `POST /v1/rl/reward` 接收 correctness、citation_support、coverage、total_tokens、latency_ms、invalid_tool_calls 和 unsupported_claim_rate，输出约束奖励。
- 轨迹格式见 `backend/app/rl/trajectory.py`。
- 没有人工金标时，correctness 只能填入人工复核值。DeepSeek 逐题结果保留弱标签元数据，不能直接写成训练金标。
