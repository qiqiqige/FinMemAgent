# PR-013 离线 GRPO 与证据质量奖励门

## 背景

DPO/KTO 之后需要验证轨迹奖励是否能同时考虑事实覆盖、文档覆盖、引用支持、表格结构、澄清质量、停止正确性、工具成功率、token 成本和延迟。奖励计算必须保留证据质量门，避免 unsupported claim 或 scope 泄漏通过其他正向项抵消。

## 目标

实现离线 GRPO group builder、可解释奖励分解、证据硬门、group-relative advantage smoke、reward registry 和 replay 结果。默认 dry-run，不调用模型，不更新权重，不修改默认 Agent 路由。

## 架构变化

- `training/grpo_group.py` 按 prompt、retrieval snapshot 和 scope 分组，拒绝弱标签、混 scope、缺少 snapshot 和重复 trace。
- `training/evidence_reward_gate.py` 检查 citation locator、citation support、evidence、unsupported claim、scope leak、token budget 和停止验证。
- `training/grpo_reward.py` 输出 RewardBreakdown，保留正向分量、成本惩罚和 hard-gate 原因。
- `training/offline_grpo.py` 计算 group-relative advantage，拒绝轨迹使用固定 fallback reward，并支持 replay。
- `training/reward_registry.py` 固化 reward version、policy/data version、配置 fingerprint、active pointer 和 rollback。
- `experiments/EXP-014-grpo-evidence-gate` 保留合成夹具、JSONL replay、配置和 smoke 报告。

## 测试与实验结果

- 目标测试：`tests/test_grpo_reward_gate.py`、`tests/test_offline_grpo_group.py`、`tests/test_offline_grpo.py`，共 `12 passed`。
- smoke 输入 9 条轨迹，5 个合法 group，6 条进入 group，weak label 1 条和混 scope 2 条在 builder 阶段拒绝。
- 4 条轨迹触发 hard evidence gate，`gate_reject_rate=0.6667`，`unsupported_claim_reject_rate=0.1667`，`scope_leak_reject_rate=0.1667`。
- `mean_reward=5.69125`、`advantage_sum=-4.0`、`clarification_reward=1.0`、`duplicate_action_penalty=0.142857`，均为合成轨迹 smoke 结果。
- `real_model_call=false`、`real_grpo_update=false`，`accuracy`、`qps`、`p95_latency_ms` 和 `gpu_deployment` 保持 `null`。

## 失败样例

- citation locator 和 support 低于 1.0 时拒绝。
- unsupported claim、scope leak 和 token overflow 使用固定拒绝 reward。
- weak label 和混 scope 在分组阶段保留拒绝原因并写入 replay 报告。
- 正确澄清可以在没有 evidence 的情况下通过，并获得澄清质量奖励。

## 回滚方式

关闭 `ENABLE_OFFLINE_GRPO=0` 后继续使用 EXP-013 shadow 策略。切换 reward registry 的 active pointer 可以回滚到历史 reward version，不删除 append-only 记录。

## 尚未解决的问题

- 当前只运行合成轨迹和规则奖励 smoke，没有执行真实 GRPO 更新、LoRA 训练或线上灰度。
- 真实人工复核轨迹、奖励权重校准和 adapter 发布仍需后续实验。
- smoke 的 reward、advantage 和延迟字段不能代表线上性能。
