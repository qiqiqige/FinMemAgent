# 策略、数据、奖励和 Adapter Registry 顶层设计

## 1. 目标

EXP-015 统一 EXP-013 的 policy registry 与 EXP-014 的 reward registry，补充 adapter artifact、数据集 artifact、配置 fingerprint、兼容性检查、active pointer 和回滚历史。Registry 是训练和 shadow 的审计元数据层，不加载模型权重，不改变默认 Agent 路由。

## 2. 输入契约

- `RegistryArtifact`：`artifact_id`、`kind`、`version`、`fingerprint`、`uri`、`sha256`、`size_bytes`、`base_model`、`architecture`、`adapter_type`、`task_type`、`metadata`。
- `PolicyBundle`：policy version、base model、adapter artifact、data version、reward version、config fingerprint、runtime constraints 和创建者。
- `CompatibilityRequest`：目标 base model、hidden size/architecture、tokenizer fingerprint、task type、GPU/runtime 约束。
- 所有 artifact 记录必须保留 source、created_at、status 和 lineage。弱标签、官方锚点只能是 analysis artifact。

## 3. 输出契约

- `RegistryRecord`：append-only、稳定 fingerprint、kind/version 唯一约束、兼容性和 lineage。
- `CompatibilityReport`：compatible、reasons、missing fields、base/tokenizer/architecture mismatch。
- `ActivationResult`：active bundle、previous bundle、rollback pointer、activation reason。
- `RegistrySnapshot`：policy/data/reward/adapter 的可复现组合、config hash 和 manifest hash。

## 4. 处理流程

1. `ArtifactRegistry` 原子写入 JSONL/manifest，禁止覆盖历史记录。
2. `BundleBuilder` 校验 policy、dataset、reward、adapter 的版本和 fingerprint，生成不可变 bundle。
3. `CompatibilityChecker` 在 activate 前检查 base model、architecture、tokenizer、task type 和 evidence-gate reward version。
4. `ActivationManager` 原子更新 active pointer，保留历史并支持显式或上一个版本回滚。
5. `RegistryReplay` 从 snapshot 重建 bundle，报告缺失或漂移的 artifact。

## 5. 失败边界与回滚

- 兼容性失败不能 activate，不能静默降级到不同 base model。
- 缺少 sha/fingerprint/lineage 的 artifact 只能 analysis-only。
- `ENABLE_POLICY_BUNDLE_ACTIVATION=0` 时不改运行时 active policy。
- 回滚只改 active pointer，不删除 append-only 历史和训练产物。
- 真实 adapter 权重仍不提交 Git，registry 只保存外部 URI、哈希和尺寸。

## 6. 验收标准

- 单测覆盖 artifact fingerprint、重复注册、bundle 构建、兼容/不兼容、原子 activate、rollback、漂移 replay 和弱标签隔离。
- smoke 至少包含一个兼容 bundle、一个 base model mismatch、一个 tokenizer mismatch 和一个 analysis-only artifact。
- 报告 `artifact_count`、`bundle_count`、`activation_success`、`rollback_success`、`compatibility_failure_count`、`drift_count`、`weight_uri_only` 和 `real_model_call=false`。
- 未测得的准确率、QPS、P95 和 GPU 指标保持 null。
