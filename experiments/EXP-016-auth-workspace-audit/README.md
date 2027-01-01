# EXP-016 认证、Workspace 隔离、文档权限和审计日志

该实验验证本地开发 token、workspace membership、文档 ACL、跨 workspace deny 和 append-only 审计日志。夹具只使用合成身份和文档元数据，不代表生产认证安全性。

运行

```powershell
conda activate pytorch
python experiments/EXP-016-auth-workspace-audit/run.py
```

结果写入 `results/smoke-report.json` 和 `results/audit.jsonl`。未测得的准确率、QPS、P95 和 GPU 指标保持 `null`。
