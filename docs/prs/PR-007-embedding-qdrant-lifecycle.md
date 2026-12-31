# PR-007 Embedding 模型、Qdrant 生命周期与增量索引

## 背景

现有 Qdrant 存储使用确定性哈希向量，缺少 embedding 模型指纹、collection schema 版本和文档增量状态。更换模型或重新解析文档时，旧向量可能与新向量混用，重复索引也会增加成本。

## 目标

提供可替换 embedding provider、版本化 collection spec、JSONL 索引 manifest 和幂等增量生命周期。每次索引都能解释跳过、替换、失败、删除和健康状态。

## 架构变化

- `backend/app/retrieval/embedding_provider.py` 提供 `EmbeddingSpec`、确定性 provider、Callable provider 和 OpenAI-compatible provider。
- `backend/app/retrieval/index_manifest.py` 提供 `IndexRecord`、计划动作、稳定 record id、状态记录和 JSONL 持久化。
- `backend/app/retrieval/qdrant_lifecycle.py` 提供 `CollectionSpec`、`QdrantLifecycle`、幂等 upsert、内容变更替换、删除、reconcile、rebuild dry-run 和 health。
- collection payload 保存 `content_hash`、`parser_version`、`embedding_fingerprint`、`index_version` 和 `doc_version_key`。

## 实验配置与结果

- 配置：`experiments/EXP-008-embedding-qdrant/config.yaml`
- 命令：`conda run -n pytorch python experiments/EXP-008-embedding-qdrant/run.py`
- 数据：两个合成文档和一次内容替换操作。
- 结果：`provider_fingerprint_stable=1.0`、`embedding_dimension_consistency=1.0`、`collection_schema_available=1.0`、`lifecycle_api_complete=1.0`、`idempotent_skip_rate=1.0`、`incremental_replace_count=2`、`stale_point_count=0`、`embedding_failure_rate=0.0`。
- 结果使用内存 fake Qdrant，未声称远程 Qdrant 线上指标。`accuracy`、`qps`、`gpu_deployment` 均保持 `null`。

## 测试结果

- `tests/test_embedding_qdrant_lifecycle.py` 通过 `6 passed`。
- 覆盖 provider 指纹与维度、manifest skip、collection schema、增量替换、删除、失败记录和 health。
- 需要在 root 汇总后再运行完整测试，确认与既有 323 个测试兼容。

## Token 变化

本项不调用回答模型。embedding 请求批次和向量维度被显式配置，未报告生产 token 或成本下降。

## 失败样例

- provider 返回错误维度时抛出 `ValueError`，生命周期记录 `failed` 和 failure range。
- 旧文档内容改变时只删除对应 `doc_id` 的 points，再写入新版本。
- embedding fingerprint 变化时 manifest 计划动作是 `new_collection`，不混写旧 schema。

## 回滚方式

关闭版本化索引开关或回滚本分支，继续使用现有 `QdrantEvidenceStore` 的 deterministic collection。

## 尚未解决的问题

- 当前实验使用 deterministic provider 和内存 fake Qdrant，尚未验证远程 Qdrant 网络故障与并发写入。
- OpenAI-compatible provider 已提供接口，尚未接入真实 embedding endpoint。
- collection alias 切换、PostgreSQL manifest 后端和连接池故障注入列入生产工程清单。
