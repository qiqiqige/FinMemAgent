# PR-011 工具选择 SFT 与停止策略

## 背景

Agent 需要学习检索、父块回填、表格读取、引用复核、澄清和停止动作的选择。现有 EXP-005 只有训练脚本 smoke，缺少统一轨迹 schema、训练资格分层和证据质量门。

## 目标

建立结构化工具动作轨迹、证据门校验、SFT JSONL 数据集、LoRA/TRL dry-run 配置和 shadow evaluator。训练监督只覆盖动作选择和停止策略，保留失败动作、scope、引用和预算信息。

## 架构变化

- `training/tool_trajectory_schema.py` 提供 `ToolAction`、`TrajectoryRecord`、验证结果和 source/eligibility/is_training_gold 字段。
- `training/trajectory_validator.py` 校验 action 类型、失败码、token 预算、引用 locator、citation support、unsupported claim 和 scope leak。
- `training/tool_action_dataset.py` 生成可回放的动作 SFT JSONL，过滤 weak label、official anchor 和 scope 泄漏记录。
- `training/shadow_policy.py` 提供规则 shadow evaluator 和 LoRA dry-run 配置，记录 action validity、stop correctness、citation gate、token gate 和 scope gate。
- `experiments/EXP-012-tool-selection-sft` 提供合成轨迹、JSONL 结果和 smoke 报告。

## 测试与实验结果

- 目标测试：`tests/test_tool_selection_sft.py`，`7 passed`。
- `valid_count=2`、`eligible_count=2`、`training_gold_count=1`，weak label 被拒绝。
- 数据集包含 `3` 个动作样本，来源统计保留 human review 和 live trace。
- shadow smoke 记录 `valid_action_rate=1.0`、`stop_correctness=0.5`、`citation_gate_pass_rate=1.0`、`token_gate_pass_rate=1.0`、`scope_gate_pass_rate=1.0`。
- dry-run 配置 `adapter=peft_lora`、`max_steps=1`、`evidence_quality_gate=true`、`real_model_call=false`。
- `accuracy`、`qps`、`gpu_deployment` 保持 `null`。

## 失败样例

- weak label 记录被验证器标为 `label_not_training_gold`。
- 缺少 failure_code 的 failed/timeout action 被拒绝。
- stop action 缺少 evidence quality gate、引用定位或含 unsupported claim 时无法进入训练资格。
- scope leak 大于零的轨迹被拒绝。

## 回滚方式

训练数据、dry-run 配置和结果只写入 EXP-012 目录。关闭 `ENABLE_SHADOW_TOOL_POLICY=0` 后继续使用规则 Agent 行为。

## 尚未解决的问题

- 当前只运行 schema、数据集和规则 shadow smoke，没有执行真实 LoRA 训练。
- 真实人工复核轨迹和偏好对仍需采集，DPO/KTO/GRPO 另列后续项。
- shadow policy 尚未接入默认 Agent 路由。
