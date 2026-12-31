# Embedding 模型、Qdrant collection 生命周期与增量索引设计

## 目标

将当前 Qdrant 的确定性哈希向量从“可用开发索引”升级为可替换的 embedding provider 和可审计的 collection 生命周期。索引必须支持模型版本、维度、距离度量、文档哈希、增量 upsert、删除和重建，避免不同 embedding 模型混写同一 collection。

本项只覆盖 embedding、Qdrant collection 和索引编排。混合 BM25/向量/结构化排序另列为后续大项，答案生成和上下文压缩不在此实现。

## 现状审计

- `backend/app/retrieval/qdrant_store.py` 已支持本地持久化和远程 Qdrant，但只使用 64 维确定性哈希向量。
- collection 不记录 embedding provider、模型版本、维度或 schema 版本，换模型后容易把不同向量写入同一 collection。
- `upsert_chunks` 没有文档版本 manifest、增量跳过、删除旧版本或失败重试状态。
- payload 有基本 `doc_id/page/evidence_id`，但没有 `content_hash`、`embedding_model`、`index_version` 和索引运行记录。
- 没有统一的 collection health、reconcile、stale document 清理和 dry-run 报告。

## 核心契约

### EmbeddingProvider

输入为一批文本，输出固定维度的浮点向量。必须暴露：

- `provider_name`
- `model_name`
- `model_revision`
- `dimensions`
- `distance`
- `normalize` 或归一化策略
- `embed_documents(texts)` 和 `embed_query(text)`

默认开发 provider 保留 `deterministic`，真实部署可接 OpenAI-compatible embedding API、sentence-transformers 或本地 Transformers。provider 失败必须返回结构化错误，不能静默回退到不同维度的模型。

### CollectionSpec

- `collection_name`
- `index_version`
- `embedding_provider`
- `embedding_model`
- `model_revision`
- `dimensions`
- `distance`
- `payload_schema_version`
- `created_at`

collection 名称由 `base_name + index_version + model fingerprint` 生成，禁止在 schema 不兼容时复用旧 collection。旧 collection 通过 alias 或配置切换，切换前必须健康检查。

### IndexRecord

每个文档版本写入一条 manifest：

- `doc_id`
- `content_hash`
- `parser_version`
- `embedding_fingerprint`
- `chunk_count`
- `upserted_count`
- `deleted_count`
- `status`，枚举 `planned/running/succeeded/failed/stale`
- `started_at/finished_at`
- `error`

记录可以放在 PostgreSQL，也允许开发模式 JSONL。Qdrant payload 至少增加 `content_hash`、`parser_version`、`embedding_fingerprint`、`index_version` 和 `indexed_at`。

## 增量索引流程

1. 解析结果进入 `plan_index(result)`，计算文档内容哈希和 embedding fingerprint。
2. 读取 manifest 和 Qdrant collection metadata。
3. 若同一 `doc_id + content_hash + embedding_fingerprint` 已成功，标记 `skipped_unchanged`，不重复向量化。
4. 若 doc_id 相同但内容哈希变化，先按 `doc_id` 删除旧 points，再批量 upsert 新 chunks。
5. 若 embedding fingerprint 或 payload schema 变化，创建新 collection，执行批量 backfill，完成 alias/配置切换后再清理旧 collection。
6. 批次失败时记录失败 chunk 范围和错误，重试必须幂等。不能返回“成功”但只写入部分批次。
7. 删除文档时同步删除 points 和 manifest，输出可审计删除计数。

## 过滤与隔离

- 所有搜索默认带 `index_version` 和 `embedding_fingerprint` 过滤。
- 支持 `doc_id`、公司、年度、产品、文档版本等 payload 过滤字段，字段不存在时返回显式能力信息。
- 只允许同一 collection 的 query vector 与其 dimensions/distance 匹配。
- point id 继续由 `evidence_id` 稳定生成，但 payload 中保存 `doc_version_key`，避免同一 evidence_id 跨版本污染。

## 健康检查与运维

`health()` 返回 collection 是否存在、配置摘要、points_count、manifest 状态计数、当前 alias 和最后一次索引错误。提供：

- `ensure_collection(spec)`
- `plan_index(result)`
- `upsert_incremental(result)`
- `delete_document(doc_id)`
- `reconcile()`
- `rebuild(target_collection, dry_run=True)`

真实远程 Qdrant 不可用时不能伪造已写入，开发本地模式可以显式使用 `storage_mode=local_persistent`。

## 资源预算

- 文本 embedding 按批次处理，默认 batch 32，单批失败可重试。
- 单文档默认 10,000 chunks 上限，超过上限必须拆批并记录。
- 生产 embedding API 使用 timeout、重试和速率限制，API key 只从环境变量读取。
- smoke 使用 deterministic provider，不下载模型、不报告 GPU 指标。

## 验收标准

### 功能

- 同一文档、同一内容哈希和同一 fingerprint 重复索引时返回 `skipped_unchanged`。
- 文档内容变化只替换该文档 points，其他文档不受影响。
- 模型或 schema 变化创建新 collection，不混写旧向量。
- 删除、失败重试、reconcile 和 health 结果可序列化并可回放。
- 本地 Qdrant persistence 与远程 Qdrant 使用同一 provider/spec 契约。

### 质量

- `idempotent_skip_rate`
- `incremental_replace_count`
- `stale_point_count`
- `collection_schema_match_rate`
- `embedding_failure_rate`
- `locator_payload_completeness`

无真实检索金标时不报告召回准确率，只报告上述索引质量指标。

### 工程

- 独立实验 `experiments/EXP-008-embedding-qdrant`，包含 README、config、run.sh、smoke 数据和 JSON 结果。
- 目标测试覆盖 provider、collection schema、增量跳过/替换、删除、失败恢复和健康检查。
- 旧 `QdrantEvidenceStore` 继续可用，迁移开关关闭时行为不变。

## 实施拆分

- Agent A 负责 `backend/app/retrieval/embedding_provider.py` 和 `backend/app/retrieval/index_manifest.py`，只实现 provider 与 manifest 契约。
- Agent B 负责 `backend/app/retrieval/qdrant_lifecycle.py`，只实现 collection spec、增量 upsert/delete/reconcile/health，复用已有 `QdrantEvidenceStore` 的 client 访问方式。
- Agent C 负责测试、EXP-008、PR 文档和日报，不改 retrieval 实现文件。

## 回滚

保留现有 `QdrantEvidenceStore` 作为开发基线。关闭 `ENABLE_VERSIONED_QDRANT_INDEX` 或回滚本分支即可恢复原 deterministic collection，不删除已有数据。
