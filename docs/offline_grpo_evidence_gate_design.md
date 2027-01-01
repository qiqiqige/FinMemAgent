# 离线 GRPO 与证据质量奖励门顶层设计

## 1. 范围

EXP-014 只实现离线轨迹上的奖励计算、group 采样契约、证据质量硬门和可回放 smoke。它不执行真实 GRPO 权重更新，不接入默认 Agent 路由，也不允许奖励模型替代原文证据。真实训练需要后续显式开启并绑定 adapter registry。

## 2. 输入和输出

输入是同一 prompt、scope、retrieval snapshot 下的候选轨迹组。每条轨迹包含 action sequence、evidence_ids、fact_ids、citation locator、support score、unsupported claim、scope leak、token_count、latency、clarification、stop reason 和 failure code。

输出包括 `RewardBreakdown`、`EvidenceGateResult`、`GRPOGroupReport` 和 `OfflineGRPOReport`。每个输出都保留 trace_id、prompt_hash、policy_version、data_version、reward_version、evidence_ids 和 gate reasons。

## 3. 奖励函数

总奖励由事实覆盖、文档覆盖、引用支持、表格/公式结构、澄清质量、停止正确性、工具成功率组成正向项，由 token 成本、延迟、重复工具调用、unsupported claim、scope leak、无效工具调用组成负向项。

证据门是硬约束。只要 locator 无效、引用支持不足、unsupported claim 大于零、scope leak 大于零、超出 token budget 或停止动作缺少验证，轨迹的最终 reward 设为 `-inf` 风格的拒绝标记并进入 fallback，不能通过其他正向项抵消。报告中同时保留原始分量，避免把拒绝伪装成低分。

## 4. 处理流程

1. `GRPOGroupBuilder` 按 prompt/snapshot/scope 分组，拒绝混 scope 或重复轨迹。
2. `EvidenceRewardGate` 先计算硬门，再计算可解释的软奖励分量。
3. `OfflineGRPOEvaluator` 在 group 内排序、计算 advantage smoke 和停止/澄清信号，不调用模型。
4. `RewardRegistry` 固化 reward version、配置 fingerprint、数据版本和 policy version。
5. 结果写入 EXP-014 JSON、JSONL 和报告，支持 replay 和失败原因统计。

## 5. 工具权限和失败边界

- 只能读取已验证证据元数据，不得自动补造 evidence 或 citation。
- 任何硬门失败都必须 fallback，不允许 RL 绕过证据门。
- 混合 scope、缺少 retrieval snapshot、弱标签或官方总分锚点只可分析，不能进入训练资格。
- 默认 `real_model_call=false`、`real_grpo_update=false`。
- 未测得的准确率、QPS、P95、GPU 指标保持 null。

## 6. 验收标准

- 单测覆盖奖励分量、硬门拒绝、group 对齐、advantage 确定性、澄清奖励、重复动作惩罚、registry fingerprint 和 replay。
- smoke 至少包含合格轨迹、citation 失败、scope leak、unsupported claim、超预算、澄清正确和混 scope 样本。
- 报告 `group_count`、`eligible_trajectory_count`、`gate_reject_rate`、`unsupported_claim_reject_rate`、`scope_leak_reject_rate`、`mean_reward`、`advantage_sum`、`clarification_reward`、`duplicate_action_penalty` 和两个 real execution flags。
- 全量回归通过。

## 7. 回滚

关闭 `ENABLE_OFFLINE_GRPO=0` 即可回到 EXP-013 shadow 策略。删除 active reward pointer 不删除 append-only registry 和历史报告。真实 GRPO 训练、adapter 发布和线上灰度另列后续任务。
