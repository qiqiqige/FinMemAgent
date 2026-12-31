# PR-010 选项级检索回归与跨文档压力测试

## 背景

多选题中的错误选项会干扰普通检索，跨文档事实也容易漏召回或被错误合并。现有旧入口没有统一 option trace、missing option、shared evidence 和跨文档覆盖报告。

## 目标

实现选项级独立 query 契约和检索服务。每个选项单独生成 query variants、调用 hybrid、执行 scope guard、去重共享证据并报告缺失选项、跨文档覆盖、引用有效性和向量回退。

## 架构变化

- `backend/app/retrieval/option_contracts.py` 提供 `OptionQuery`、`OptionEvidence`、`OptionRetrievalReport`。
- `backend/app/retrieval/option_query_builder.py` 生成互不混入其他选项文本的 query variants，并保留 doc_ids/scope/request trace。
- `backend/app/retrieval/option_retrieval_service.py` 提供独立 option orchestration、shared evidence merge、missing options、scope rejection、fallback 和 latency trace。
- `experiments/EXP-011-option-crossdoc` 提供合成跨文档压力 smoke。

## 实验结果

- 目标测试：`6 passed`。
- 全量回归：`347 passed, 13 skipped, 4 warnings`。
- EXP-011 实测：`option_coverage_at_k=0.6667`、`missing_option_rate=0.3333`、`cross_document_coverage_at_k=3`、`option_evidence_overlap=1`、`distractor_contamination_rate=0.0`、`citation_locator_valid_rate=1.0`、`vector_fallback_rate=1.0`。
- P95 使用 20 次合成内存适配器调用，不能代表线上延迟。`accuracy`、`qps`、`gpu_deployment` 保持 `null`。

## 失败样例

- 选项 C 没有证据时进入 `missing_options`，不会用 A/B 证据代填。
- 同一 evidence 命中 A/B 时合并 `option_keys`，保留 overlap trace。
- scope guard 正确拒绝跨公司证据时 `scope_rejected_count` 增加，`scope_leak_rate` 不把拒绝误计为泄漏。
- vector 不可用时每个 option 的 fallback trace 保留 `vector_unavailable`。

## 回滚方式

通过 `ENABLE_OPTION_REGRESSION=0` 关闭新服务，继续使用 `RetrievalService.search_options` 和旧 `agent.retrieve.option_retrieval`。

## 尚未解决的问题

- 当前 smoke 使用合成 hybrid 和内存适配器，未验证真实 Qdrant 跨文档压力。
- distractor contamination 仍需人工标注样本定义，当前只报告 smoke 值。
- 新 option service 尚未替换默认 Agent 路由入口，需后续 shadow mode 接入。
