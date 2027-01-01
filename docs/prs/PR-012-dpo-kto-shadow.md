# PR-012 DPO/KTO 偏好训练与 Shadow Mode

## 背景

EXP-012 已建立工具动作轨迹和证据门，但缺少同一任务下候选动作序列的偏好建模。偏好训练需要绑定同一 prompt、检索快照和 scope，避免把弱标签或错误证据写入训练数据。

## 目标

增加可审计的 PreferencePair 契约、chosen/rejected 证据门、DPO/KTO JSONL formatter、policy/data/reward/config registry 和离线 shadow evaluator。实验默认 dry-run，不执行真实权重更新或真实模型调用。

## 架构变化

- `training/preference_contracts.py` 定义 `PreferenceCandidate`、`PreferencePair`、`PreferenceGateResult` 和数据集报告。
- `training/preference_gate.py` 检查 prompt、检索快照、scope、引用定位、引用支持、unsupported claim、token budget 和停止动作。
- `training/preference_builder.py` 过滤弱标签、官方锚点、未对齐样本和 chosen 门禁失败样本。
- `training/preference_formatter.py` 输出 TRL 兼容的 DPO 与 KTO JSONL。
- `training/policy_registry.py` 提供 append-only registry、稳定 fingerprint、active pointer 和 rollback。
- `training/preference_shadow.py` 以规则策略回放偏好对，证据门失败时 fallback，默认 `real_model_call=false`。
- `experiments/EXP-013-dpo-kto-shadow` 保留合成数据、配置、运行脚本和 smoke 报告。

## 测试结果

- `tests/test_dpo_kto_shadow.py` 通过 6 个测试。
- EXP-013 smoke 处理 5 个偏好对，2 个进入训练资格，1 个 weak label 被拒绝，1 个 chosen 证据门失败，1 个 rejected timeout 诊断样本被保留。
- DPO 输出 2 条样本，KTO 输出 4 条样本。
- shadow 记录 `shadow_preference_accuracy=1.0`、`evidence_gate_pass_rate=1.0`、`chosen_gate_pass_rate=1.0`、`unsupported_claim_rate=0.0`、`scope_leak_rate=0.0`、`fallback_count=0`。
- `token_delta=465.0`、`latency_delta_ms=-635.0` 仅为合成候选之间的差值，不能代表线上性能。
- `accuracy`、`qps`、`gpu_deployment` 均保持 `null`。

## 失败样例

- weak label pair 被标记为 `label_not_training_gold`。
- chosen 缺失 evidence、无效 locator、引用支持不足或存在 scope leak 时被拒绝。
- rejected timeout 作为诊断候选保留，shadow 选择 chosen 并记录 fallback 依据。

## 回滚方式

关闭 `ENABLE_PREFERENCE_SHADOW=0` 后继续使用 EXP-012 规则策略。registry 通过 active pointer rollback 切换历史 policy，不删除 append-only 记录。

## 尚未解决的问题

- 当前只验证结构化契约、JSONL 格式和规则 shadow，没有执行真实 DPO/KTO 权重训练。
- 偏好样本来自合成夹具，真实人工偏好和 adapter 灰度仍需采集。
- 离线 GRPO、线上 shadow 路由和训练产物管理另列后续实验。
