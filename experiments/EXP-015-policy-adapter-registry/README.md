# EXP-015 策略、数据、奖励和 Adapter Registry

该实验验证统一 registry 对 artifact fingerprint、policy bundle、兼容性检查、active pointer、rollback 和 replay 的支持。adapter 只记录外部 URI、sha256 和大小，不把权重文件放入 Git。

运行

```powershell
conda activate pytorch
bash experiments/EXP-015-policy-adapter-registry/run.sh
```

夹具包含一个兼容的 Qwen bundle、base model mismatch、tokenizer mismatch、弱标签 analysis-only artifact 和 adapter URI-only 记录。结果写入 `results/smoke-report.json`、`results/registry` 和 `results/replay.json`。

结果是本地合成 smoke，未执行真实模型调用或权重加载。未测得的准确率、QPS、P95 和 GPU 指标保持 `null`。
