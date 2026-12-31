# PR-010 选项级检索回归集与跨文档压力测试

## 背景

多选题的错误选项会干扰普通检索，跨文档事实也容易漏召回或混入其他选项。旧选项检索入口没有统一的 option trace、共享证据、缺失选项和跨文档覆盖报告。

## 目标

为每个 option key 建立独立 query、证据和 trace，支持缺失选项、共享证据、scope guard、引用定位、向量故障回退和跨文档 coverage。实验只报告结构化召回指标，不推断逐题答案。

## 架构变化

- `option_contracts.py` 提供 `OptionQuery`、`OptionEvidence`、`OptionRetrievalReport`。
- `option_query_builder.py` 按 option key 独立生成 query variants，保留 question_id、doc_ids、scope_query 和 request trace。
- `option_retrieval_service.py` 逐选项调用 hybrid，合并共享证据、记录缺失 option、scope rejection、citation locator 和 latency。
- `experiments/EXP-011-option-crossdoc` 提供三选项、跨三文档、共享证据和向量回退 smoke。

## 测试与实验

- 目标测试：`tests/test_option_crossdoc_regression.py`，`6 passed`。
- smoke 指标：`option_coverage_at_k=0.6667`、`missing_option_rate=0.3333`、`cross_document_coverage_at_k=3`、`option_evidence_overlap=1`、`distractor_contamination_rate=0.0`、`citation_locator_valid_rate=1.0`、`scope_leak_rate=0.0`、`vector_fallback_rate=1.0`。
- P95 由 20 次内存适配器运行得到 `p95_option_latency_ms=0.361`，仅作为合成 smoke 记录。
- `accuracy`、`qps`、`gpu_deployment` 均保持 `null`。

## 失败样例

- option C 无证据时进入 `missing_options`，不会继承 A/B 的证据。
- 同一 evidence_id 命中 A/B 时保留 `option_keys=[A,B]` 并记录 overlap。
- scope guard 拒绝其他公司的证据，返回空 option evidence 和 scope rejection trace。
- vector adapter 故障时每个 option 的 fallback trace 会保留 `vector_unavailable`。

## 回滚方式

保留 `RetrievalService.search_options` 与旧 option retrieval 入口。关闭新服务开关即可回到兼容基线。

## 尚未解决的问题

- 当前使用合成材料和内存 hybrid adapter，尚未接入真实公开数据回归集。
- distractor contamination 仍需要人工标注或规则金标才能测真实值。
- 新 OptionRetrievalService 尚未替换现有 Agent 默认入口。
