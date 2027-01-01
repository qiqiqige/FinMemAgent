# EXP-017 请求治理

该实验验证 SecretProvider、secret redaction、token bucket 限流、workspace key 隔离、request cancellation、deadline enforcement 和 retry policy。默认使用进程内测试实现，结果只覆盖合成 smoke。

运行

```powershell
conda activate pytorch
bash experiments/EXP-017-request-governance/run.sh
```

结果写入 `results/smoke-report.json`。准确率、QPS、P95 和 GPU 指标没有在本实验测量时保持 `null`。
