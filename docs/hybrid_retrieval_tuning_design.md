# BM25、向量与结构化字段混合检索调优设计

## 目标

将当前只在内存运行的 BM25 检索与 Qdrant 向量检索、结构化字段过滤统一为证据候选层。结果需要保留每个召回通道的分数、查询变体、过滤条件和融合理由，供 Verifier、上下文压缩器和评测使用。混合检索不能绕过 doc/company/year/product/version 隔离。

本项只做召回与融合，不训练 reranker，不改变答案生成。真实 embedding provider 使用上一项的 `EmbeddingSpec` 和 Qdrant lifecycle。没有金标时只测召回覆盖、文档多样性、引用定位和延迟，不声称准确率提升。

## 现状审计

- `LexicalIndex` 已实现轻量 BM25，支持 table_only、doc_ids 和选项查询扩展。
- `RetrievalService` 直接把 BM25 结果转为候选，支持父块回填和选项级按文档轮询。
- `QdrantEvidenceStore` 已能做向量查询，但没有统一候选 schema、过滤字段、融合分数和通道 trace。
- 结构化字段主要藏在 `DocumentChunk.metadata`，没有标准化 company/year/product/version/unit 过滤协议。
- 没有 RRF/归一化融合、通道去重、文档覆盖约束和低质量回退报告。

## 统一数据契约

### RetrievalQuery

- `raw_query`
- `expanded_queries`
- `doc_ids`
- `filters`，支持 `company`、`year`、`product`、`document_version`、`domain`、`unit`、`table_only`
- `options`，选项级查询内容
- `top_k`、`per_channel_k`、`min_support_score`
- `request_id` 和 `trace_id`

### ChannelHit

- `evidence_id`、`doc_id`、`page`、`parent_id`、`table_id`
- `channel`，枚举 `bm25/vector/structured`
- `raw_score`、`normalized_score`
- `query_variant`
- `metadata` 和 `citation`

### FusedEvidence

- `evidence_id`
- `fused_score`
- `channel_scores`
- `doc_coverage_rank`
- `fact_ids`
- `citation`
- `dedupe_key`
- `filter_match`
- `trace`，包含通道、查询变体、丢弃原因和回退原因

## 处理流程

1. **查询规范化**
   - 解析公司、年度、产品、单位和表格意图，保留原始问题。
   - 生成主查询、同义词/数字归一化查询和每个选项查询。
2. **并行召回**
   - BM25 使用 `LexicalIndex`，返回词法分数和查询变体。
   - 向量使用 versioned Qdrant，强制携带 embedding fingerprint/index_version 过滤。
   - 结构化通道先做 metadata/filter 候选，再按字段匹配分排序。
3. **分数归一化**
   - 每通道独立做 min-max 或 rank normalization，空通道不参与分母。
   - 分数和原始值都保留，不把不同量纲直接相加。
4. **融合与去重**
   - 默认 Reciprocal Rank Fusion，支持配置通道权重。
   - 同一 evidence_id 合并 channel_scores，父子块按 `parent_id` 去重复但保留回填关系。
   - 表格原子证据优先保留完整 header/unit/table_id。
5. **约束重排**
   - 先满足明确 doc/company/year/version 过滤。
   - 采用文档多样性上限和事实覆盖奖励，避免单一文档霸占 top_k。
   - 选项检索要求每个 option_key 至少有一次独立召回或记录缺失。
6. **低质量回退**
   - 向量不可用时返回 BM25 + structured，并在 trace 标记 `vector_unavailable`。
   - BM25 无命中时允许 vector/structured 继续，不返回伪造 hit。
   - 所有通道低于阈值时输出 `needs_clarification` 建议，不让答案模型直接猜测。

## 结构化字段协议

`metadata` 统一字段名：`company_id`、`company_name`、`fiscal_year`、`product_id`、`product_name`、`document_version`、`domain`、`unit`、`currency`、`table_id`。解析器只写可观察值，未知字段为空，不让检索器从文本臆测硬过滤。

## 工具权限、预算和 trace

Retrieval Agent 只能调用 lexical/vector/structured search、query expansion 和 evidence dedupe 工具。默认每通道 `per_channel_k=24`，融合后 `top_k=8`，向量查询超时 800ms，BM25 超时 200ms。每个通道记录查询、命中数、耗时、失败类型、过滤条件和返回 evidence_id。融合结果要能被 `ContextCompressor` 直接消费。

## 验收标准

### 功能

- 同一查询可得到 BM25、vector、structured 三通道 hit 和统一 `FusedEvidence`。
- RRF 融合可解释，去重后保留 channel_scores、引用和 trace。
- company/year/product/version/table_only 过滤在每个通道一致。
- 向量故障时自动回退且有明确标记，不伪造向量结果。
- 选项级查询保留 option_key 和缺失选项记录。
- 父子块、表格证据、文档多样性和事实覆盖约束不回归。

### 质量指标

- `channel_hit_rate`
- `evidence_dedup_rate`
- `cross_channel_overlap`
- `structured_filter_precision_smoke`
- `document_coverage_at_k`
- `option_coverage_at_k`
- `citation_locator_valid_rate`
- `vector_fallback_rate`
- `P95 retrieval latency`

无金标时不写答案准确率。所有指标必须来自固定 smoke 或真实回归集并保留数据版本。

## 实施拆分

- Agent A 负责 `backend/app/retrieval/hybrid_contracts.py` 和 `backend/app/retrieval/structured_channel.py`，只实现查询/hit/fused 数据契约和结构化字段通道。
- Agent B 负责 `backend/app/retrieval/hybrid_service.py`，只实现 BM25/vector/structured 并行召回、归一化、RRF、去重、多样性和回退。
- Agent C 负责测试、EXP-009、PR 文档和日报，不修改 retrieval 实现文件。

## 回滚

保留现有 `RetrievalService` 作为兼容入口。通过 `ENABLE_HYBRID_RETRIEVAL=0` 关闭混合层，回到 BM25 基线。新层只产生候选，不改变现有答案生成。
