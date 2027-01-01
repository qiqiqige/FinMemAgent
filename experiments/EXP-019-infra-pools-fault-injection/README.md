# EXP-019 基础设施连接池与故障注入

该实验验证 Qdrant、Redis、PostgreSQL 的连接租约、池耗尽、健康降级、backend fail mode 和受控故障注入。smoke 使用进程内 fake backend，不代表真实服务连接或线上 QPS。

运行

```powershell
conda activate pytorch
python experiments/EXP-019-infra-pools-fault-injection/run.py
```

结果写入 `results/smoke-report.json`。准确率、QPS、P95 和 GPU 指标保持 `null`。
