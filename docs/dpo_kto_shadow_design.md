# DPO/KTO 偏好训练与 Shadow Mode 顶层设计

## 1. 背景与范围

EXP-012 已建立工具动作轨迹、训练资格和证据质量门，但仍缺少对“同一任务下哪个动作序列更好”的偏好建模。EXP-013 只覆盖偏好样本契约、DPO/KTO dry-run 配置和 shadow evaluator，不执行真实权重训练，不改变默认线上路由。

目标是把偏好训练限制在可审计的 Agent 行为层。偏好对必须绑定同一输入、同一证据集或同一检索快照，chosen 需要通过证据质量门，rejected 允许作为诊断样本但不能含跨 scope 泄漏、伪引用或不可解释的安全绕过。训练数据、策略版本和 shadow 结果都必须可回放。

## 2. 输入契约

- `PreferencePair`：`pair_id`、`prompt_hash`、`task_type`、`chosen`、`rejected`、`source`、`confidence`、`is_training_gold`、`eligibility`。
- 每个候选包含结构化动作序列、工具调用结果、evidence_ids、fact_ids、scope、token_count、latency_ms、unsupported_claim_count、citation_support_score、failure_code。
- `EvidenceGateInput`：引用定位、事实覆盖、scope leak、unsupported claim、token budget、文档覆盖和停止动作结果。
- `PolicyVersion`：base model、adapter、训练算法、数据版本、奖励版本、配置哈希和创建时间。

## 3. 输出契约

- `PreferenceDatasetReport`：候选对总数、可训练对数、弱标签拒绝数、chosen/rejected 门禁失败数、去重数和原因统计。
- `PreferenceExample`：TRL DPO/KTO 兼容的 prompt/chosen/rejected 或 KTO label，同时保留审计元数据。
- `ShadowDecision`：policy_version、selected_action、reference_action、gate_result、divergence_reason、would_route、would_stop、fallback。
- `PreferenceRunReport`：dataset_version、policy_version、pair_count、shadow 选择率、证据门通过率、unsupported claim、scope leak、token/延迟差异、真实模型调用标记。

## 4. 处理流程

1. `PreferenceBuilder` 对齐同一 prompt 和 retrieval snapshot，拒绝无法对齐的偏好对。
2. `PreferenceGate` 先验证 chosen，再验证 rejected 的可诊断性。任何 chosen 证据门失败的 pair 不进入训练。
3. `DPO/KTO Formatter` 输出 JSONL，支持 `loss_type=dpo|kto`，不把弱标签和官方总分锚点当训练 gold。
4. `ShadowPreferencePolicy` 在规则策略或可选 adapter 上离线回放，比较选择、停止、证据门和成本。
5. `Registry` 写入不可变 policy/data/reward/config fingerprint，回滚只改变 active pointer，不覆盖历史记录。

## 5. 工具权限与失败边界

- 本实验只能读取已验证轨迹和证据元数据，不能自行补写原文证据。
- shadow mode 不发送真实模型请求，除非显式设置 `ENABLE_REAL_PREFERENCE_MODEL=1`，默认 false。
- 证据门失败时只能返回 `reject_and_fallback`，不能让偏好 loss 绕过门禁。
- scope leak、unsupported claim、无 locator 的 chosen 直接拒绝。
- 真实训练和线上路由接入属于后续变更，EXP-013 不修改 Agent 默认行为。

## 6. 验收标准

- 目标测试覆盖 schema、对齐、门禁、DPO/KTO 格式、registry、shadow fallback 和回放确定性。
- synthetic smoke 至少包含 human-reviewed gold、live trace、weak label、chosen 失败和 rejected 诊断样本。
- 报告 `pair_count`、`eligible_pair_count`、`weak_label_rejected`、`chosen_gate_pass_rate`、`shadow_preference_accuracy`、`evidence_gate_pass_rate`、`unsupported_claim_rate`、`scope_leak_rate`、`token_delta`、`latency_delta_ms`、`real_model_call`。
- 全量测试通过，所有未实测准确率、QPS、GPU 指标保持 null。

## 7. 回滚与后续

- 关闭 `ENABLE_PREFERENCE_SHADOW=0` 即可回到 EXP-012 规则策略。
- 删除或替换 active policy pointer 不删除历史 registry 和报告。
- DPO/KTO 真训练、偏好人工复核扩充、离线 GRPO 和线上灰度另列 EXP-014 以后任务。
