# 无金标评测与人工复核闭环设计

## 目标

建立一个不会把 DeepSeek 弱标签或官方总分误当逐题金标的评测层。评测结果必须同时回答三个问题。

1. 原始问题和材料是否被正确解析、召回和定位。
2. 当前回答的引用、表格、单位、跨文档覆盖和工具轨迹是否可审计。
3. 哪些样本经过人工复核，可以进入训练或偏好优化。

## 数据分层

每条记录都要有 `record_kind` 和 `provenance`。

| record_kind | 内容 | 逐题准确率 | 训练资格 |
| --- | --- | --- | --- |
| `raw_question` | 原始问题、选项和材料引用 | 不计算 | 不可训练 |
| `weak_label` | DeepSeek 逐题结果 | 不计算 | 只可进入 evaluation 或 preference candidate |
| `official_anchor` | 官方 87 分等版本级锚点 | 不计算 | 不可训练 |
| `human_review` | 人工复核答案、引用和质量标签 | 只在字段完整时计算 | 按审核状态决定 |

`is_training_gold=true` 只能由人工复核记录显式设置。`official_anchor` 永远不能转换成逐题金标。弱标签必须保留 `source`、`confidence`、`eligibility` 和原始载荷哈希。

## 记录契约

每条 `EvaluationRecord` 至少包含以下字段。

- `qid`
- `record_kind`
- `question`
- `doc_ids`
- `answer`
- `citations`
- `evidence`
- `trace`
- `token_used`
- `latency_ms`
- `source`
- `confidence`
- `is_training_gold`
- `eligibility`
- `review_status`
- `dataset_version`

人工复核可以补充 `reviewer_id`、`reviewed_at`、`gold_answer`、`claim_labels`、`unit_consistent`、`clarification_correct` 和 `review_notes`。导入器需要拒绝缺少 `qid`、`record_kind` 或来源信息的记录。

## 评测指标

无金标样本优先计算组件质量和工程指标。

- `table_structure_completeness`
- `citation_locator_validity`
- `citation_support_rate`
- `cross_document_coverage`
- `fact_coverage`
- `unsupported_claim_rate`
- `unit_consistency_rate`
- `tool_success_rate`
- `tokens_per_query`
- `p95_latency_ms`
- `clarification_correctness`

逐题 accuracy 只从 `human_review` 且 `is_training_gold=true` 的记录计算。输出必须声明 `accuracy_eligible_count`。没有符合条件的记录时，输出 `accuracy=null`，禁止输出伪造的零分或总分。

## 输出契约

评测运行器输出一个 JSON 报告，包含 `dataset_version`、`source_breakdown`、`training_eligibility`、`metrics`、`accuracy`、`excluded_records` 和 `limitations`。报告必须能够追溯到输入文件哈希和运行配置。

## 实现边界

- 不修改线上 chat 答案逻辑。
- 不把评测结果写入模型训练目录。
- 不从官方总分反推逐题标签。
- 不把弱标签的高置信度当成人工复核。
- 所有结果先写 `experiments/EXP-006-evaluation-loop/results`，稳定接口再合并主线。

## 验收标准

1. 导入 raw、weak、official anchor 和 human review 四类记录时能保留来源和资格字段。
2. 弱标签与官方锚点不会进入逐题 accuracy 或训练金标统计。
3. 合成 smoke 数据能生成表格、引用、覆盖、unsupported claim、单位、工具、Token、延迟和澄清指标。
4. P95 在少于 20 条样本时使用明确的小样本规则，并在报告中记录样本数。
5. 评测报告可重复生成，包含输入哈希、配置和限制说明。
6. 单元测试覆盖拒绝非法金标、官方锚点隔离、弱标签 eligibility 和无金标 accuracy=null。
