# PR-014 策略、数据、奖励和 Adapter Registry

## 背景

EXP-013 和 EXP-014 已分别生成 policy/reward registry，但 adapter、数据和 bundle 仍缺少统一的可兼容、可回滚记录。

## 目标

统一 artifact fingerprint、policy bundle、base/tokenizer/architecture/task 兼容检查、active pointer、rollback 和 replay。adapter 只记录外部 URI、哈希与尺寸。

## 测试与 smoke

- 核心、兼容和集成测试共 `13 passed`，覆盖 artifact 幂等、bundle、激活/回滚、模型与 tokenizer mismatch、漂移 replay、弱标签隔离。
- EXP-015 smoke 记录 `artifact_count=4`、`bundle_count=2`、兼容激活和回滚成功、`compatibility_failure_count=2`、`analysis_only_rejected=true`、`drift_count=0`、`replayable=true`。
- `real_model_call=false`、`real_weight_load=false`，准确率、QPS、P95 和 GPU 指标保持 `null`。

## 限制与回滚

- 当前只验证 registry 元数据，不下载或加载 adapter 权重。
- 关闭 `ENABLE_POLICY_BUNDLE_ACTIVATION=0` 后不会改变运行时 active policy。回滚只切换 pointer，不删除历史。
