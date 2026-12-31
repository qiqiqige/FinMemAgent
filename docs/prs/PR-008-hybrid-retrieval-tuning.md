# PR-008 BM25、向量与结构化混合检索调优

## 背景

当前线上检索服务以 BM25 为主，Qdrant 向量和结构化字段没有统一的 hit、过滤和融合契约。跨文档、表格和选项检索容易失去通道来源，也缺少向量故障的可追踪回退。

## 目标

提供统一 RetrievalQuery、ChannelHit 和 FusedEvidence 契约，加入结构化字段过滤、RRF 融合、通道去重、文档多样性、选项级召回和向量不可用回退。

## 实验

EXP-009 使用合成财报片段验证 BM25/vector/structured 通道、RRF、过滤、文档覆盖、引用定位和回退 trace。准确率、QPS 和 GPU 指标保持 null。

## 测试

- `tests/test_hybrid_retrieval.py` 覆盖六个契约和服务行为测试。
- 目标测试命令为 `conda run -n pytorch python -m pytest -q tests/test_hybrid_retrieval.py`。
- 全量回归：`335 passed, 13 skipped, 4 warnings`。

## 已知限制

当前 smoke 使用合成片段和内存适配器，未声明真实向量召回提升。真实 Qdrant filter、跨文档回归集和线上延迟仍需后续验证。`hybrid_service.py` 暂时保留兼容性的 `ChannelHit/FusedEvidence` 本地类型，与 `hybrid_contracts.py` 同名契约存在重复，后续统一出口时需要保持序列化字段兼容。
