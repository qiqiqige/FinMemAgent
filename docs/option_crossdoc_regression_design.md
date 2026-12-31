# 选项级检索回归集与跨文档压力测试设计

## 目标

把多选题/判断题的每个选项当成独立检索任务，建立可回放的选项查询、证据覆盖和跨文档压力测试。错误选项只能作为独立查询输入，不能污染其他选项的 query、证据或 scope。实验报告只描述召回和引用结构，不把 DeepSeek 弱标签或官方总分当逐题金标。

## 现状与风险

- `RetrievalService.search_options` 已按 option key 运行查询，但返回结果只保留最后一个 option_key，重复证据的多选项覆盖关系不完整。
- `agent.retrieve.option_retrieval` 兼容旧 `RetrievalResult`，没有统一的 option trace、缺失选项记录和跨文档覆盖指标。
- 现有测试只有单个 fake index，未覆盖选项干扰、跨公司/年度、表格证据和低质量回退。
- 公开数据没有逐题官方金标，不能用选项召回结果推断答案准确率。

## 数据契约

### OptionQuery

- `question_id`
- `option_key`
- `option_text`
- `query_variants`
- `doc_ids`
- `scope_query`
- `top_k`
- `request_id`

### OptionEvidence

- `option_key`
- `evidence_id`、`doc_id`、`page`、`table_id`
- `support_score`
- `channel_scores`
- `citation`
- `fact_ids`
- `scope_key`
- `trace`

### OptionRetrievalReport

- `option_keys`
- `covered_options`
- `missing_options`
- `cross_document_coverage`
- `option_evidence_overlap`
- `distractor_contamination_rate`
- `citation_locator_valid_rate`
- `fallbacks`
- `latency_samples`

## 处理流程

1. 读取原始问题和选项，按 option key 稳定排序。
2. 为每个选项生成独立 query variants，保留 question、option_text、实体 scope 和 doc_ids。禁止把其他选项文本拼进当前选项查询。
3. 每个选项独立调用 hybrid retrieval，记录 channel trace 和失败原因。
4. 对同一 option 的证据去重，保留 `option_keys` 集合和所有通道分数。证据跨选项重合时只记录 overlap，不把它复制成不同事实。
5. 施加 scope guard，跨公司/年度/产品/版本候选必须被拒绝或触发澄清。
6. 对每个 option 计算覆盖和引用定位。缺少证据的 option 进入 `missing_options`，不能由其他 option 的证据代填。
7. 跨文档压力测试要求同一事实分散在至少两个文档，记录文档多样性和漏召回，不生成答案标签。

## 干扰控制

- query、metadata 和 trace 始终带 `option_key`。
- option A 的关键词不能进入 option B 的 query variants，除非它们出现在原始 question 中。
- 同一 evidence_id 命中多个 option 时保留 `option_keys=[A,B]` 并标记 `shared_evidence`。
- 低质量或空召回只影响当前 option，不能导致全题直接猜测。
- 选项查询和证据必须继承同一 `scope_key`，scope 不匹配优先于分数。

## 指标

- `option_coverage_at_k`
- `missing_option_rate`
- `cross_document_coverage_at_k`
- `option_evidence_overlap`
- `distractor_contamination_rate`
- `citation_locator_valid_rate`
- `scope_leak_rate`
- `vector_fallback_rate`
- `P95 option retrieval latency`

没有人工复核时不报告答案准确率、F1 或官方分数推断。固定 smoke 和真实回归集必须带 dataset_version、source、eligibility。

## 工具权限与预算

Option Retrieval Agent 只能调用 query builder、hybrid retrieval、scope guard 和 evidence dedupe 工具，不调用答案模型。默认每个选项 top_k=8，最多 32 个选项候选，单 option 预算独立计数。trace 必须保存每个 option 的 latency、token estimate、channel status 和缺失原因。

## 验收标准

- 选项 A/B/C 独立 query，互不污染。
- 缺失选项被明确列出，不能被其他选项的证据掩盖。
- 同一 evidence 命中多个选项时可解释，引用 locator 有效。
- 跨公司、年度、产品和版本的候选不泄漏。
- 跨文档事实分布的压力 smoke 能报告 coverage、overlap、fallback 和 P95。
- 现有 `tests/test_option_retrieval.py` 和全量测试不回归。

## 实施拆分

- Agent A 负责 `backend/app/retrieval/option_contracts.py` 和 `backend/app/retrieval/option_query_builder.py`，只实现 OptionQuery/OptionEvidence/Report 以及独立 query variants。
- Agent B 负责 `backend/app/retrieval/option_retrieval_service.py`，只实现按选项调用 hybrid、去重、coverage、scope/fallback trace。
- Agent C 负责测试、EXP-011、PR 文档和日报，不修改 retrieval 实现文件。

## 回滚

保留 `RetrievalService.search_options` 和旧 `agent.retrieve.option_retrieval` 作为兼容基线。通过 `ENABLE_OPTION_REGRESSION=0` 关闭新服务，恢复旧入口。
