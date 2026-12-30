# FinGraph Insight 彻底重构架构

## 1. 事实基线和重构边界

### 可复用的事实

来自赛事资料和现有简历的可复用事实

1. 任务覆盖年报指标比较、监管条款、保险条款、金融合同和行业研报。
2. 原有系统遇到全文输入超出经济上下文、表格切碎、跨文档漏召回和错误选项干扰召回。
3. 已有父子分块、按需父文回填、跨页表格恢复、BM25F、逐文档召回、加权 RRF 和贪心证据选择。
4. 已做上下文压缩和金标回归，项目记录中的 Token 用量约从 229 万降到约 38 万。
5. 赛事约束要求推理阶段使用 Qwen 系列模型，文档预处理可以使用 PDF/OCR/表格解析工具。

这些内容只作为问题建模和实验对照。上游仓库不会被顶层运行时导入，也不会作为插件继续执行。

### 新架构需要实现的能力

1. LangGraph 中的显式状态和可恢复执行。
2. Planner、Retriever、Table Analyst、Verifier、Synthesizer 等角色化 Agent。
3. Pydantic 工具输入、Function Calling、超时、幂等、权限和失败重试。
4. 多轮会话状态、长期偏好和可回读证据记忆。
5. FastAPI 服务、前端工作台、异步解析任务、日志和观测。
6. 基于轨迹的离线评测、偏好数据和受约束 Agentic RL。
7. 以上下文压缩为核心的证据状态，而不是把旧流水线包成一个工具。

## 2. 业务闭环

### 文档上传

1. API 网关验证文件类型、大小、租户和病毒扫描结果。
2. 对 PDF 优先使用 Docling 或 MinerU 解析布局、阅读顺序和表格。保留 PyMuPDF 坐标回退路径。
3. 生成 `DocumentManifest`，包含文件哈希、页数、版本、公司、报告年度、领域和解析器版本。
4. 将段落、条款、表格、公式和图片描述写入结构化存储，向量和关键词索引使用同一 `evidence_id`。
5. 跨页表格合并必须保留原页范围、多级表头、单位、行列坐标和续表关系。

### 复杂问答

1. Planner 从问题中识别公司、期间、指标、单位、比较关系和问题类型。
2. Retriever 生成多条查询。包括原题、指标别名、去掉候选数字的查询、条款编号查询和表格查询。
3. 检索采用关键词、向量、结构化字段和逐文档候选的混合策略。RRF 结果必须经过文档覆盖约束。
4. Table Analyst 对表格读取、单位换算和算式执行使用类型化工具，禁止模型直接伪造结果。
5. Verifier 对每个陈述绑定引用，检查引用是否包含数值、时间、主体和条件。出现冲突时回到 Planner 重新检索。
6. Synthesizer 只读取经过预算选择和校验的证据，输出答案、引用、置信度、缺失信息和下一步澄清问题。

## 3. LangGraph 状态

```python
class AgentState(TypedDict, total=False):
    thread_id: str
    query: str
    doc_ids: list[str]
    task_type: str
    plan: list[dict]
    required_facts: list[str]
    candidate_evidence: list[dict]
    selected_evidence: list[dict]
    table_facts: list[dict]
    memory: dict
    token_budget: int
    token_used: int
    tool_trace: list[dict]
    agent_messages: list[dict]
    compressed_context: str
    compression_stats: dict[str, float | int]
    route_action: str
    citations: list[dict]
    answer: str
    quality: dict[str, float]
    needs_clarification: bool
    status: str
```

`thread_id` 是多轮会话的主键。生产环境中将 LangGraph checkpoint 写到 PostgreSQL，短期中间结果放 Redis，文档和解析产物放对象存储。

## 4. Agent 角色

| 角色 | 输入 | 工具 | 输出 | 失败处理 |
| --- | --- | --- | --- | --- |
| Supervisor / Planner | 用户问题、会话记忆 | `inspect_schema`、`ask_clarification` | 任务计划和事实清单 | 信息不足时中断并询问 |
| Document Agent | 文件和解析任务 | `parse_document`、`read_page` | 文档清单、表格和段落 | 降级到 PyMuPDF，记录解析质量 |
| Retrieval Agent | 任务计划、文档范围 | `search_corpus`、`search_table` | 候选证据 | 召回不足时扩展别名和文档范围 |
| Table Analyst | 表格证据、算式 | `read_table`、`calculate` | 结构化事实和单位换算 | 单位不明时拒绝计算 |
| Evidence Verifier | 断言和证据 | `verify_citation`、`check_conflict` | 支持分、冲突和缺口 | 回到 Retrieval 或要求人工确认 |
| Synthesis Agent | 已审计证据 | `format_answer` | 带引用答案 | 没有证据时只能输出澄清请求 |
| Memory Agent | 历史轮次和反馈 | `compress_memory`、`recall_evidence` | 低冗余记忆 | 保留原文定位，摘要不能替代证据 |

## 5. Token 控制策略

1. 预算分层。解析摘要、检索、表格计算、验证和最终回答各有预算，不允许某一步消耗全部预算。
2. 证据优先。已引用证据优先保留，新增事实覆盖和文档多样性作为贪心增益，重复文本施加惩罚。
3. 上下文分级。短查询使用候选片段，出现“上述、该事项、除外、前述”时按需回填父块，再读取相邻条款。
4. 记忆分层。用户偏好、任务状态、证据定位和回答摘要分开存储。摘要只用于导航，原文引用始终可回读。
5. 缓存分层。文档解析和向量计算按文件哈希缓存，重复查询使用 query normalization 和结果缓存，模型调用使用前缀缓存。
6. 成本门禁。超过预算自动减少候选数量、切换短回答模板或请求用户缩小范围。

### 压缩上下文的核心实现

旧赛事方案里最有价值的思想是先把文档事实压成可定位的候选，再按任务需要补充上下文。新架构把它提升为所有 Agent 共用的 `ContextCompressor`

1. 先按表格 ID 聚合行，表格作为原子证据组进入预算选择，避免切碎表头、单位和行列关系。
2. 以事实覆盖、文档多样性、支持分和结构类型计算增益，使用可回放的贪心选择控制 Token。
3. 选中子块后，只在预算允许时回填父块，摘要只做导航，原文 evidence_id 和页码定位始终保留。
4. 记录 `compression_ratio`、`covered_facts`、`selected_documents` 和 `token_used`，让每次压缩成为可比较实验。
5. RL 的动作空间优化检索、回填、表格读取和停止时机，不能修改压缩后的引用或绕过质量门。

## 6. 安全和可审计

- Function Calling 通过注册表暴露，工具输入全部经过 Pydantic 校验。
- 计算器使用 AST 白名单或独立沙箱，禁止 `eval` 和任意系统调用。
- 文档内容视为不可信输入，检索文本不能覆盖系统策略和工具权限。
- 每个模型调用、检索、工具调用和人工反馈写入 trace_id、thread_id、版本号、Token 和延迟。
- 对金融结论展示引用原文、页码、表格单元格和计算公式，不把模型内部思考链作为审计凭证。

## 7. 服务拓扑

```text
Browser / Next.js
        |
FastAPI Gateway -- Auth / Rate limit / SSE
        |
LangGraph Runtime -- Postgres Checkpoint -- Redis Cache
   |       |          |
Retrieval  Tools      Observability
   |       |          |-- Phoenix or Langfuse
Qdrant + BM25  Object Storage  Metrics / Alerts
```

生产部署建议从 Docker Compose 起步，后续将解析任务和长推理拆成队列消费者。模型服务采用 OpenAI-compatible API，可接 vLLM 的本地 Qwen 服务。
