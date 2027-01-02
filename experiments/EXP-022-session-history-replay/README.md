# EXP-022 会话历史、搜索、导出与失败样例回放

本实验验证会话 JSONL 持久化、关键词搜索、workspace 隔离、JSON/Markdown 导出、失败会话 dry-run 回放和前端契约。

## 运行

```bash
python experiments/EXP-022-session-history-replay/run.py
```

runner 只使用临时目录和静态文件，不调用真实模型或远程 API。回放只返回白名单请求参数，除非显式 `execute=true`，否则不会重新执行 chat。

## 结果解释

`session_persist_rate`、`history_search_hit_rate`、`export_schema_valid_rate`、`failed_replay_dry_run_rate`、`secret_redaction_rate`、`cross_workspace_leak_rate` 和 `frontend_history_contract_rate` 是本实验的可验收指标。准确率、QPS、P95 和 GPU 指标保持 `null`。
