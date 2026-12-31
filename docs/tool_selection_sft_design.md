# 工具选择 SFT 与停止策略设计

## 目标

基于真实 Agent 执行轨迹训练工具选择和停止策略，先优化“下一步调用什么工具、是否扩展文档、是否回填父块、是否读取完整表格、是否复核引用、何时澄清/停止”，不训练最终答案模型。训练数据必须保留证据门和失败轨迹，避免模型学会绕过引用验证。

## 现状与边界

- EXP-005 已有 PEFT/TRL tool-policy smoke 和极小合成样本，证明训练脚本可 dry-run，但没有统一轨迹 schema、数据 eligibility 和证据质量门。
- Agent runtime 已有结构化 handoff、trace 和工具调用记录，但不同 Agent 的 action 参数、失败原因和停止理由仍需归一。
- 公开题目没有逐题官方答案，DeepSeek 结果只能作为弱标签，不得直接生成答案 SFT 金标。

## 轨迹契约

### ToolAction

- `trace_id`、`thread_id`、`step_id`
- `agent_role`
- `observation_digest`
- `action_type`，枚举 `search_bm25/search_vector/search_structured/expand_doc/refill_parent/read_table/calculate/verify_citation/clarify/stop`
- `tool_name`、`arguments`
- `scope_key`、`evidence_ids`
- `token_budget_before/after`
- `latency_ms`
- `result_status`，`succeeded/empty/failed/timeout`
- `failure_code`
- `next_action`、`stop_reason`
- `evidence_quality_gate`

### TrajectoryRecord

- `trajectory_id`
- `question_hash`、`dataset_version`
- `source`，`live_trace/synthetic/replay/human_review`
- `eligibility`、`is_training_gold`
- `actions`
- `final_scope`
- `unsupported_claim_rate`
- `citation_support_rate`
- `tool_success_rate`
- `token_cost`
- `latency_ms`
- `human_preference`、`review_notes`

## 数据分层

1. **live_trace**：真实规则 Agent 轨迹，默认可用于行为克隆，但未人工复核时 `is_training_gold=false`。
2. **replay**：从失败样例回放生成的对比轨迹，保留失败原因，不能伪装成正例。
3. **human_review**：人工确认动作是否合理，可进入 SFT gold 或偏好对。
4. **weak_label**：DeepSeek 逐题结果只作为检索/规划提示，默认 `eligibility=analysis_only`，禁止最终答案 SFT。
5. **official_anchor**：版本级 87 分只作为锚点，不生成逐题 action label。

## 生成正例的规则

- 正例动作必须通过 evidence quality gate，引用定位有效且 scope 不泄漏。
- 低质量检索、unsupported claim、无效工具参数、重复调用和超预算动作只能进入 hard negative 或失败轨迹。
- 停止正例要求事实覆盖达到阈值、引用复核通过或已正确请求澄清。
- 何时扩展文档/回填父块/读取完整表格由规则 Agent 和人工复核共同决定，不能从答案文本反推。

## 训练流程

1. 从 coordinator trace exporter 采集结构化动作，不采集 API key、原始敏感文档或未脱敏 prompt。
2. 运行 schema validator、scope validator、citation support gate 和去重器。
3. 生成 `tool_action_sft.jsonl`，每条样本包含 observation、合法工具列表、目标 action、失败边界和停止理由。
4. 先用 Transformers + PEFT LoRA 做行为克隆 dry-run，保留 base model 对照。
5. 在 shadow mode 只记录模型建议，不改变线上工具调用。比较 action validity、无效调用、停止质量和 token 成本。
6. 通过人工 review 后再做 DPO/KTO 偏好数据。GRPO 另列后续项，不能在本项绕过 evidence gate。

## 奖励/门禁边界

训练前硬门禁：

- `citation_locator_valid_rate == 1` 才能作为正例。
- `unsupported_claim_rate == 0` 才能作为停止正例。
- `scope_leak_rate == 0` 才能进入训练。
- 失败工具调用必须保留 failure_code。
- Token、延迟、无效调用只作为辅助字段，不能奖励模型跳过证据。

## 验收标准

- 可从现有 trace 生成、校验和分层保存工具动作数据。
- schema validator 能拒绝缺 action、缺工具参数、scope 泄漏和无引用停止正例。
- PEFT/TRL dry-run 只报告数据/训练可运行性，不报告答案准确率。
- shadow evaluator 报告 action validity、tool success、stop correctness、citation gate pass、token/query 和 P95 latency。
- 旧 runtime 和答案生成不被训练分支改变。

## 实施拆分

- Agent A 负责 `training/tool_trajectory_schema.py` 和 `training/trajectory_validator.py`，只实现 schema、eligibility 和 evidence gate。
- Agent B 负责 `training/tool_action_dataset.py` 和 `training/shadow_policy.py`，只实现 JSONL 数据集生成、LoRA/TRL dry-run 配置和 shadow action evaluator。
- Agent C 负责测试、EXP-012、PR 文档和日报，不修改 training 实现文件。

## 回滚

训练产物只写入 `experiments/EXP-012-tool-selection-sft`，不覆盖基础模型和线上 Agent 路由。关闭 `ENABLE_SHADOW_TOOL_POLICY=0` 即可恢复规则 Agent 行为。
