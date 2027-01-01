# EXP-013 DPO/KTO 偏好训练与 Shadow Mode

本实验验证偏好对的对齐、证据质量门、DPO/KTO JSONL 格式、策略注册和规则 shadow 回放。数据是合成夹具，覆盖人工复核 gold、live trace、weak label、chosen 门禁失败和 rejected 诊断样本。

运行方式

```powershell
conda run -n pytorch python experiments/EXP-013-dpo-kto-shadow/run.py
```

实验默认 `real_model_call=false`，不会执行真实 DPO/KTO 权重训练。`accuracy`、`qps`、`gpu_deployment` 保持 `null`。
