# EXP-018 PostgreSQL 生命周期

该实验验证 migration manifest、checksum drift、backup/restore preflight、workspace deletion tombstone、retention 和 legal hold。当前使用合成 fake adapter，运行结果不代表真实 PostgreSQL RPO/RTO。

```powershell
conda activate pytorch
python experiments/EXP-018-postgres-lifecycle/run.py
```

结果写入 `results/smoke-report.json`。准确率、QPS、P95 和 GPU 指标保持 `null`。
